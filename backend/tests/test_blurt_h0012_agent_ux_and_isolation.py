"""Offline tests for Blurt H-0012 (SA-18..SA-23): pin/rename, multi-format upload search, disk purge, strict per-account isolation."""

from __future__ import annotations

import io
import json
from pathlib import Path
import sqlite3
import zipfile

from fastapi.testclient import TestClient

from test_governance_and_qa import _setup_temp_data_repo
from workbench.auth import create_user
from workbench.config import WorkbenchSettings
from workbench.extraction.session_store import (
    ensure_extraction_session_tables,
    get_extraction_session_root_dir,
)
from workbench.main import create_app
from workbench.qa_engine.citation_verifier import verify_turn_citations_json
from workbench.qa_engine.qa_attachments import (
    get_qa_attachments_dir,
    sync_qa_attachments_to_session_dir,
)
from workbench.qa_engine.qa_native_tools import build_v2_native_tools
from workbench.qa_engine.sessions import get_session_dir


def _make_settings(
    tmp_path: Path,
    *,
    data_dir: Path,
    auth_enabled: bool = True,
) -> WorkbenchSettings:
    corpus_dir = tmp_path / "corpus"
    corpus_dir.mkdir(parents=True, exist_ok=True)
    return WorkbenchSettings(
        data_dir=data_dir,
        corpus_dir=corpus_dir,
        auth_enabled=auth_enabled,
        auth_secret="h0012-test-hmac-secret",
        invite_code="H0012-INVITE",
        admin_username="admin_a",
        admin_password="AdminAPassword1!",
        frontend_dist_dir=tmp_path / "no-dist",
    )


def _make_minimal_docx(paragraphs: list[str], *, inject_xxe: bool = False) -> bytes:
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", compression=zipfile.ZIP_DEFLATED) as zf:
        zf.writestr(
            "[Content_Types].xml",
            '<?xml version="1.0" encoding="UTF-8"?>'
            '<Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types">'
            '<Default Extension="xml" ContentType="application/xml"/>'
            "</Types>",
        )
        p_xml = "".join(
            f"<w:p><w:r><w:t>{p}</w:t></w:r></w:p>" for p in paragraphs
        )
        doctype = '<!DOCTYPE foo [<!ENTITY xxe SYSTEM "file:///etc/passwd">]>' if inject_xxe else ""
        doc_xml = (
            '<?xml version="1.0" encoding="UTF-8"?>'
            f"{doctype}"
            '<w:document xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main">'
            f"<w:body>{p_xml}</w:body></w:document>"
        )
        zf.writestr("word/document.xml", doc_xml)
    return buf.getvalue()


def _make_minimal_pdf(lines: list[str]) -> bytes:
    """Create a valid 1-page PDF with multi-line selectable Helvetica text layer."""
    cmds = ["BT", "/F1 11 Tf", "50 750 Td", "16 TL"]
    for idx, line in enumerate(lines):
        safe = line.replace("\\", "\\\\").replace("(", "\\(").replace(")", "\\)")
        cmds.append(f"({safe}) Tj" if idx == 0 else f"T* ({safe}) Tj")
    cmds.append("ET")
    stream = ("\n".join(cmds) + "\n").encode("latin-1")
    objs = [
        b"1 0 obj << /Type /Catalog /Pages 2 0 R >> endobj\n",
        b"2 0 obj << /Type /Pages /Kids [3 0 R] /Count 1 >> endobj\n",
        b"3 0 obj << /Type /Page /Parent 2 0 R /MediaBox [0 0 612 792] /Contents 4 0 R /Resources << /Font << /F1 5 0 R >> >> >> endobj\n",
        f"4 0 obj << /Length {len(stream)} >> stream\n".encode("latin-1")
        + stream
        + b"endstream endobj\n",
        b"5 0 obj << /Type /Font /Subtype /Type1 /BaseFont /Helvetica >> endobj\n",
    ]
    out = bytearray(b"%PDF-1.4\n")
    offsets = [0]
    for obj in objs:
        offsets.append(len(out))
        out.extend(obj)
    xref_pos = len(out)
    out.extend(f"xref\n0 {len(offsets)}\n0000000000 65535 f \n".encode("latin-1"))
    for off in offsets[1:]:
        out.extend(f"{off:010d} 00000 n \n".encode("latin-1"))
    out.extend(
        f"trailer << /Size {len(offsets)} /Root 1 0 R >>\nstartxref\n{xref_pos}\n%%EOF\n".encode(
            "latin-1"
        )
    )
    return bytes(out)


def test_sa23_strict_per_account_isolation_including_two_admins(tmp_path: Path):
    """Two accounts—even when BOTH are admin—cannot list, view, edit, upload to, or delete each other's sessions."""
    data_dir, _actor = _setup_temp_data_repo(tmp_path)
    settings = _make_settings(tmp_path, data_dir=data_dir, auth_enabled=True)
    app = create_app(settings)

    # Create a second admin account `admin_b` and a regular member `member_c`
    create_user(
        data_dir,
        username="admin_b",
        display_name="管理员B",
        password="AdminBPassword1!",
        role="admin",
    )
    create_user(
        data_dir,
        username="member_c",
        display_name="成员C",
        password="MemberCPassword1!",
        role="member",
    )

    client_a = TestClient(app)
    client_b = TestClient(app)
    client_c = TestClient(app)

    assert client_a.post(
        "/api/v1/auth/login", json={"username": "admin_a", "password": "AdminAPassword1!"}
    ).status_code == 200
    assert client_b.post(
        "/api/v1/auth/login", json={"username": "admin_b", "password": "AdminBPassword1!"}
    ).status_code == 200
    assert client_c.post(
        "/api/v1/auth/login", json={"username": "member_c", "password": "MemberCPassword1!"}
    ).status_code == 200

    # Admin A creates a Builder session and a QA session + QA attachment
    bld_a = client_a.post(
        "/api/v1/extraction/sessions",
        json={"mode": "incremental", "domain_id": "lfp", "target_module_id": "M2", "title": "AdminA建本体"},
    )
    assert bld_a.status_code == 201
    bld_sid = bld_a.json()["session"]["session_id"]

    qa_a = client_a.post(
        "/api/v1/agent/sessions",
        json={"scopes": [{"domain_id": "lfp", "module_id": "M2"}], "title": "AdminA问答"},
    )
    assert qa_a.status_code == 201
    qa_sid = qa_a.json()["session"]["session_id"]

    up_a = client_a.post(
        "/api/v1/agent/attachments",
        data={"qa_session_id": qa_sid},
        files={"file": ("secret_a.txt", b"Admin A private experimental parameter: 745 C calcination.", "text/plain")},
    )
    assert up_a.status_code == 201

    # Admin B & Member C see ZERO of Admin A's sessions (even with ?all=true!)
    for other in (client_b, client_c):
        assert other.get("/api/v1/extraction/sessions").json()["sessions"] == []
        assert other.get("/api/v1/extraction/sessions?all=true").json()["sessions"] == []
        assert other.get("/api/v1/agent/sessions").json()["sessions"] == []
        assert other.get("/api/v1/agent/sessions?all=true").json()["sessions"] == []

        # Single-session operations strictly return 403
        assert other.get(f"/api/v1/extraction/sessions/{bld_sid}").status_code == 403
        assert other.patch(f"/api/v1/extraction/sessions/{bld_sid}", json={"title": "hacked"}).status_code == 403
        assert other.patch(f"/api/v1/extraction/sessions/{bld_sid}", json={"pinned": True}).status_code == 403
        assert other.post(f"/api/v1/extraction/sessions/{bld_sid}/stop").status_code == 403
        assert other.delete(f"/api/v1/extraction/sessions/{bld_sid}").status_code == 403
        assert other.post(
            f"/api/v1/extraction/sessions/{bld_sid}/upload",
            files={"file": ("x.txt", b"hello", "text/plain")},
        ).status_code == 403

        assert other.get(f"/api/v1/agent/sessions/{qa_sid}").status_code == 403
        assert other.patch(f"/api/v1/agent/sessions/{qa_sid}", json={"title": "hacked"}).status_code == 403
        assert other.delete(f"/api/v1/agent/sessions/{qa_sid}").status_code == 403
        assert other.get(f"/api/v1/agent/attachments/{qa_sid}").status_code == 403
        assert other.delete(f"/api/v1/agent/attachments/{qa_sid}").status_code == 403

    # Admin A still sees and owns their sessions cleanly
    assert len(client_a.get("/api/v1/extraction/sessions").json()["sessions"]) == 1
    assert len(client_a.get("/api/v1/agent/sessions").json()["sessions"]) == 1
    assert len(client_a.get(f"/api/v1/agent/attachments/{qa_sid}").json()["attachments"]) == 1


def test_sa18_sa22_pin_rename_and_full_disk_sqlite_purge(tmp_path: Path):
    """Pinning sorts pinned sessions first, renaming persists without altering locked targets, and delete purges SQLite + disk."""
    data_dir, _actor = _setup_temp_data_repo(tmp_path)
    settings = _make_settings(tmp_path, data_dir=data_dir, auth_enabled=False)
    app = create_app(settings)
    client = TestClient(app)

    # Create two Builder sessions
    s1 = client.post(
        "/api/v1/extraction/sessions",
        json={"mode": "incremental", "domain_id": "lfp", "target_module_id": "M2", "title": "旧会话一"},
    ).json()["session"]["session_id"]
    s2 = client.post(
        "/api/v1/extraction/sessions",
        json={"mode": "incremental", "domain_id": "lfp", "target_module_id": "M2", "title": "新会话二"},
    ).json()["session"]["session_id"]

    # Pin older session s1 -> s1 must move to top
    pin_res = client.patch(f"/api/v1/extraction/sessions/{s1}", json={"pinned": True})
    assert pin_res.status_code == 200
    assert pin_res.json()["session"]["pinned"] is True
    listed = client.get("/api/v1/extraction/sessions").json()["sessions"]
    assert [s["session_id"] for s in listed[:2]] == [s1, s2]

    # Rename s1 and reject empty title
    assert client.patch(f"/api/v1/extraction/sessions/{s1}", json={"title": "   "}).status_code == 422
    ren_res = client.patch(f"/api/v1/extraction/sessions/{s1}", json={"title": "磷酸铁锂碳包覆精修"})
    assert ren_res.status_code == 200
    assert ren_res.json()["session"]["title"] == "磷酸铁锂碳包覆精修"
    assert ren_res.json()["session"]["domain_id"] == "lfp"
    assert ren_res.json()["session"]["target_module_id"] == "M2"

    # Stage upload + synthetic draft.json in s1 disk directory
    up_bld = client.post(
        f"/api/v1/extraction/sessions/{s1}/upload",
        files={"file": ("notes.md", b"# Carbon Coating\n\nSintering temperature is 720 C for 8 h.", "text/markdown")},
    )
    assert up_bld.status_code == 201
    s1_root = get_extraction_session_root_dir(data_dir, s1)
    (s1_root / "session" / "draft.json").write_text('{"test": true}\n', encoding="utf-8")
    assert s1_root.is_dir()

    # Delete s1 -> SQLite rows AND entire disk directory must vanish
    del_res = client.delete(f"/api/v1/extraction/sessions/{s1}")
    assert del_res.status_code == 200
    assert not s1_root.exists()
    sqlite_path = ensure_extraction_session_tables(data_dir)
    with sqlite3.connect(str(sqlite_path)) as conn:
        assert conn.execute("SELECT COUNT(*) FROM extraction_sessions WHERE session_id = ?", (s1,)).fetchone()[0] == 0
        assert conn.execute("SELECT COUNT(*) FROM extraction_session_messages WHERE session_id = ?", (s1,)).fetchone()[0] == 0

    # QA sessions: pin, rename, attach file, delete -> disk + attachments fully purged
    q1 = client.post(
        "/api/v1/agent/sessions",
        json={"scopes": [{"domain_id": "lfp", "module_id": "M2"}], "title": "QA旧一"},
    ).json()["session"]["session_id"]
    q2 = client.post(
        "/api/v1/agent/sessions",
        json={"scopes": [{"domain_id": "lfp", "module_id": "M2"}], "title": "QA新二"},
    ).json()["session"]["session_id"]
    assert client.patch(f"/api/v1/agent/sessions/{q1}", json={"pinned": True, "title": "置顶问答"}).status_code == 200
    qlist = client.get("/api/v1/agent/sessions").json()["sessions"]
    assert qlist[0]["session_id"] == q1
    assert qlist[0]["pinned"] is True
    assert qlist[0]["title"] == "置顶问答"

    assert client.post(
        "/api/v1/agent/attachments",
        data={"qa_session_id": q1},
        files={"file": ("exp.csv", b"temp_c,capacity_mah_g\n700,158.4\n750,162.1\n", "text/csv")},
    ).status_code == 201
    q1_dir = get_session_dir(data_dir, q1)
    q1_att_dir = get_qa_attachments_dir(data_dir, "local", q1)
    assert q1_dir.is_dir() and q1_att_dir.is_dir()

    assert client.delete(f"/api/v1/agent/sessions/{q1}").status_code == 200
    assert not q1_dir.exists()
    assert not q1_att_dir.exists()

    # Path traversal rejected with HTTP 400
    assert client.delete("/api/v1/agent/attachments/..%2Fevil").status_code in (400, 404)
    assert client.post(
        "/api/v1/agent/attachments",
        data={"qa_session_id": "../escape"},
        files={"file": ("a.txt", b"hi", "text/plain")},
    ).status_code == 400


def test_sa21_multiformat_uploads_library_read_and_citation_verification(tmp_path: Path):
    """Upload .txt/.md/.csv/.xml/.docx/.pdf, verify security guards, library_read search/read, and verbatim citation verification."""
    data_dir, _actor = _setup_temp_data_repo(tmp_path)
    settings = _make_settings(tmp_path, data_dir=data_dir, auth_enabled=False)
    app = create_app(settings)
    client = TestClient(app)

    # 1. Builder multi-format uploads (.txt, .md, .csv, .xml, .docx, .pdf)
    bld_sid = client.post(
        "/api/v1/extraction/sessions",
        json={"mode": "incremental", "domain_id": "lfp", "target_module_id": "M2"},
    ).json()["session"]["session_id"]

    docx_bytes = _make_minimal_docx(
        [
            "Spray drying inlet temperature was maintained at 215 °C with slurry solid content of 42 wt%.",
            "Subsequent calcination under N2 atmosphere produced uniform carbon-coated LiFePO4 particles.",
        ]
    )
    pdf_bytes = _make_minimal_pdf(
        [
            "Solid-state sintering of carbon-coated LiFePO4 cathode powder was carried out at 710 C under flowing nitrogen.",
            "The resulting particles exhibited an average secondary particle diameter D50 of 1.45 micrometers and uniform carbon shell.",
            "Electrochemical cycling at 0.1 C rate delivered a reversible discharge capacity of 161.2 mAh/g with stable coulombic efficiency.",
            "Controlled atmosphere conditioning minimized residual moisture and prevented surface Fe3+ impurity phase formation.",
        ]
    )

    sample_files = [
        ("note.txt", b"Binder ratio is 2.5 wt% PVDF in NMP solvent.", "text/plain"),
        ("protocol.md", b"# Drying Protocol\n\nVacuum drying at 120 C for 12 hours removes residual moisture.", "text/markdown"),
        ("metrics.csv", b"sample,temp_c,d50_um\nLFP-A,720,1.45\nLFP-B,750,1.82\n", "text/csv"),
        ("record.xml", b"<experiment><title>Coating</title><detail>Glucose carbon source 8 wt%.</detail></experiment>", "application/xml"),
        ("report.docx", docx_bytes, "application/vnd.openxmlformats-officedocument.wordprocessingml.document"),
        ("paper.pdf", pdf_bytes, "application/pdf"),
    ]
    for fname, raw, ctype in sample_files:
        res = client.post(
            f"/api/v1/extraction/sessions/{bld_sid}/upload",
            files={"file": (fname, raw, ctype)},
        )
        assert res.status_code == 201, f"Failed uploading {fname}: {res.text}"
        body = res.json()
        assert body["ok"] is True
        assert body["block_count"] >= 1
        assert body["readable"] is True

    # XXE DOCX must be rejected
    bad_docx = _make_minimal_docx(["evil"], inject_xxe=True)
    xxe_res = client.post(
        f"/api/v1/extraction/sessions/{bld_sid}/upload",
        files={"file": ("evil.docx", bad_docx, "application/octet-stream")},
    )
    assert xxe_res.status_code == 422

    # Verify session_dir/uploads/ contains the uploaded parsed files
    bld_uploads = get_extraction_session_root_dir(data_dir, bld_sid) / "session" / "uploads"
    assert bld_uploads.is_dir()
    assert len(list(bld_uploads.glob("*.parsed.md"))) >= 6

    # 2. QA multi-format upload -> sync to session_dir/uploads -> library_read search/read -> submit_citations verbatim verification!
    qa_sid = client.post(
        "/api/v1/agent/sessions",
        json={"scopes": [{"domain_id": "lfp", "module_id": "M2"}], "title": "附件检索验证"},
    ).json()["session"]["session_id"]

    up_qa = client.post(
        "/api/v1/agent/attachments",
        data={"qa_session_id": qa_sid},
        files={
            "file": (
                "spray_drying_report.docx",
                docx_bytes,
                "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
            )
        },
    )
    assert up_qa.status_code == 201
    att_id = up_qa.json()["attachment"]["attachment_id"]
    assert att_id.startswith("UPL_")

    qa_sdir = get_session_dir(data_dir, qa_sid)
    synced = sync_qa_attachments_to_session_dir(
        data_dir=data_dir, owner_key="local", qa_session_id=qa_sid, session_dir=qa_sdir
    )
    assert len(synced) == 1

    scopes = [{"domain_id": "lfp", "version": "1.0.0", "module_id": "M2"}]
    _specs, handlers = build_v2_native_tools(
        data_dir=data_dir,
        session_dir=qa_sdir,
        allowed_scopes=scopes,
        corpus_dir=settings.corpus_dir,
        web_search_enabled=False,
        is_offline=True,
    )

    search_out = handlers["library_read"]({"action": "search", "query": "215 °C 42 wt%"}, 1)
    assert att_id in search_out
    assert "215" in search_out

    read_out = handlers["library_read"]({"action": "read", "source_id": att_id}, 2)
    assert "Spray drying inlet temperature was maintained at 215 °C" in read_out

    cite_out = handlers["submit_citations"](
        {
            "citations": [
                {
                    "ref": 1,
                    "source_type": "library",
                    "domain_id": "lfp",
                    "source_id": att_id,
                    "location": "文档正文 ¶1",
                    "quote": "Spray drying inlet temperature was maintained at 215 °C with slurry solid content of 42 wt%.",
                    "summary": "喷雾干燥进风温度控制在 215 °C，浆料固含量 42 wt%。",
                }
            ]
        },
        3,
    )
    assert "VERIFIED (verbatim_quote)" in cite_out

    verified = verify_turn_citations_json(
        data_dir=data_dir,
        session_dir=qa_sdir,
        answer_text="根据上传报告，喷雾干燥进风温度为 215 °C[1]。",
        scopes=scopes,
        corpus_dir=settings.corpus_dir,
        web_search_enabled=False,
        offline_stub=True,
    )
    assert len(verified) == 1
    assert verified[0]["quote_kind"] == "verbatim_quote"
    assert verified[0]["source_id"] == att_id


def test_p1_1_qa_delete_tombstone_blocks_inflight_stream_resurrection(tmp_path: Path):
    """P1-1: Deleting a QA session with an active stream tombstones it so late save/finalize cannot resurrect meta.json."""
    import threading

    from workbench.qa_engine.qa_cancel_registry import (
        finalize_aborted_qa_turn,
        register_active_qa_turn,
        unregister_active_qa_turn,
    )
    from workbench.qa_engine.sessions import save_session_turn

    data_dir, _actor = _setup_temp_data_repo(tmp_path)
    settings = _make_settings(tmp_path, data_dir=data_dir, auth_enabled=False)
    app = create_app(settings)
    client = TestClient(app)

    q1 = client.post(
        "/api/v1/agent/sessions",
        json={"scopes": [{"domain_id": "lfp", "module_id": "M2"}], "title": "流式竞态测试"},
    ).json()["session"]["session_id"]

    cancel_ev = threading.Event()
    register_active_qa_turn(data_dir, q1, cancel_ev)
    worker_done = threading.Event()
    thread_errors: list[Exception] = []

    def _simulate_inflight_stream() -> None:
        import time
        from workbench.qa_engine.llm_config import resolve_runtime_llm

        try:
            cancel_ev.wait(timeout=3.0)
            runtime_llm = resolve_runtime_llm(data_dir, force_offline=True)
            # Simulate late stream teardown attempting both aborted finalize and normal turn save
            finalize_aborted_qa_turn(
                data_dir=data_dir,
                session_id=q1,
                persisted_scopes=[{"domain_id": "lfp", "version": "1.0.0", "module_id": "M2"}],
                user_text="你好",
                submit_text="残余回复",
                emitted_chunks=["残余"],
                tool_steps=[],
                trace_steps=[],
                active_tool={},
                runtime_llm=runtime_llm,
                started=time.time() - 1.0,
                turn_num=1,
                web_search_enabled=False,
                persist=True,
            )
            save_session_turn(
                data_dir=data_dir,
                session_id=q1,
                user_text="你好",
                assistant_record={
                    "id": "a_resurrect_test",
                    "role": "assistant",
                    "content": "复活测试回复",
                    "mode": "offline",
                },
                context_used_pct=1.0,
            )
        except Exception as exc:  # pragma: no cover
            thread_errors.append(exc)
        finally:
            unregister_active_qa_turn(data_dir, q1, cancel_ev)
            worker_done.set()

    t = threading.Thread(target=_simulate_inflight_stream, daemon=True)
    t.start()
    del_res = client.delete(f"/api/v1/agent/sessions/{q1}")
    assert del_res.status_code == 200
    assert worker_done.wait(timeout=3.0)
    assert thread_errors == []

    q1_dir = get_session_dir(data_dir, q1)
    assert not q1_dir.exists()
    assert not (q1_dir / "meta.json").exists()
    assert all(s["session_id"] != q1 for s in client.get("/api/v1/agent/sessions").json()["sessions"])


def test_p1_2_legacy_unowned_sessions_claimed_only_by_primary_admin(tmp_path: Path):
    """P1-2: Pre-auth blank/anonymous sessions migrate to primary admin; second admin and member stay strictly isolated."""
    data_dir, _actor = _setup_temp_data_repo(tmp_path)

    # Phase 1: pre-auth local mode creates legacy sessions + attachment under `local`
    pre_app = create_app(_make_settings(tmp_path, data_dir=data_dir, auth_enabled=False))
    pre_client = TestClient(pre_app)
    bld_sid = pre_client.post(
        "/api/v1/extraction/sessions",
        json={"mode": "incremental", "domain_id": "lfp", "target_module_id": "M2", "title": "历史建本体"},
    ).json()["session"]["session_id"]
    qa_sid = pre_client.post(
        "/api/v1/agent/sessions",
        json={"scopes": [{"domain_id": "lfp", "module_id": "M2"}], "title": "历史问答"},
    ).json()["session"]["session_id"]
    assert pre_client.post(
        "/api/v1/agent/attachments",
        data={"qa_session_id": qa_sid},
        files={"file": ("legacy.txt", b"Legacy calcination note at 705 C.", "text/plain")},
    ).status_code == 201

    # Explicitly simulate blank/anonymous created_by from pre-auth builds
    sqlite_path = ensure_extraction_session_tables(data_dir)
    with sqlite3.connect(str(sqlite_path)) as conn:
        conn.execute("UPDATE extraction_sessions SET created_by = '' WHERE session_id = ?", (bld_sid,))
        conn.commit()
    qa_meta_path = get_session_dir(data_dir, qa_sid) / "meta.json"
    qa_meta = json.loads(qa_meta_path.read_text(encoding="utf-8"))
    qa_meta["created_by"] = "anonymous"
    qa_meta_path.write_text(json.dumps(qa_meta, ensure_ascii=False, indent=2), encoding="utf-8")

    # Phase 2: enable auth with primary admin_a + second admin_b + member_c
    auth_app = create_app(_make_settings(tmp_path, data_dir=data_dir, auth_enabled=True))
    create_user(data_dir, username="admin_b", display_name="管理员B", password="AdminBPassword1!", role="admin")
    create_user(data_dir, username="member_c", display_name="成员C", password="MemberCPassword1!", role="member")

    client_a = TestClient(auth_app)
    client_b = TestClient(auth_app)
    client_c = TestClient(auth_app)
    assert client_a.post("/api/v1/auth/login", json={"username": "admin_a", "password": "AdminAPassword1!"}).status_code == 200
    assert client_b.post("/api/v1/auth/login", json={"username": "admin_b", "password": "AdminBPassword1!"}).status_code == 200
    assert client_c.post("/api/v1/auth/login", json={"username": "member_c", "password": "MemberCPassword1!"}).status_code == 200

    # Primary admin_a sees and controls legacy sessions + migrated attachments
    assert [s["session_id"] for s in client_a.get("/api/v1/extraction/sessions").json()["sessions"]] == [bld_sid]
    assert [s["session_id"] for s in client_a.get("/api/v1/agent/sessions").json()["sessions"]] == [qa_sid]
    assert len(client_a.get(f"/api/v1/agent/attachments/{qa_sid}").json()["attachments"]) == 1
    assert client_a.patch(f"/api/v1/extraction/sessions/{bld_sid}", json={"title": "已认领历史建本体"}).status_code == 200

    # Second admin_b and member_c remain 100% isolated (0 sessions, 403 on direct access)
    for other in (client_b, client_c):
        assert other.get("/api/v1/extraction/sessions").json()["sessions"] == []
        assert other.get("/api/v1/agent/sessions").json()["sessions"] == []
        assert other.get(f"/api/v1/extraction/sessions/{bld_sid}").status_code == 403
        assert other.get(f"/api/v1/agent/sessions/{qa_sid}").status_code == 403
        assert other.get(f"/api/v1/agent/attachments/{qa_sid}").status_code == 403


def test_p1_3_builder_formal_xml_and_oai_pmh_reject_xxe_fail_closed(tmp_path: Path):
    """P1-3: Builder formal XML upload, domain literature XML upload, OAI-PMH unwrapper, and JATS parser reject DTD/ENTITY."""
    import pytest

    from workbench.corpus.parsers import parse_jats_xml_to_markdown
    from workbench.extraction.academic_fetcher import unwrap_oai_pmh_article_if_present

    data_dir, _actor = _setup_temp_data_repo(tmp_path)
    app = create_app(_make_settings(tmp_path, data_dir=data_dir, auth_enabled=False))
    client = TestClient(app)

    xxe_jats = (
        b'<?xml version="1.0" encoding="UTF-8"?>'
        b'<!DOCTYPE article [<!ENTITY xxe SYSTEM "file:///etc/passwd">]>'
        b"<article><front><article-meta><title-group><article-title>&xxe;</article-title></title-group></article-meta></front>"
        b"<body><sec><title>Intro</title><p>Content &xxe;</p></sec></body></article>"
    )

    bld_sid = client.post(
        "/api/v1/extraction/sessions",
        json={"mode": "incremental", "domain_id": "lfp", "target_module_id": "M2"},
    ).json()["session"]["session_id"]

    res_sess = client.post(
        f"/api/v1/extraction/sessions/{bld_sid}/upload",
        files={"file": ("xxe_jats.xml", xxe_jats, "application/xml")},
    )
    assert res_sess.status_code == 422

    res_dom = client.post(
        "/api/v1/domains/lfp/literature/upload",
        files={"file": ("xxe_jats.xml", xxe_jats, "application/xml")},
    )
    assert res_dom.status_code == 422

    with pytest.raises(ValueError, match="DOCTYPE|ENTITY"):
        unwrap_oai_pmh_article_if_present(xxe_jats)

    xxe_file = tmp_path / "bad_jats.xml"
    xxe_file.write_bytes(xxe_jats)
    with pytest.raises(ValueError, match="DOCTYPE|ENTITY"):
        parse_jats_xml_to_markdown(xxe_file)


def test_p1_4_qa_upl_attachment_reader_http_200_and_cross_account_403(tmp_path: Path):
    """P1-4: Literature reader GET endpoint resolves QA `UPL_*` attachments with highlight & enforces owner 403."""
    data_dir, _actor = _setup_temp_data_repo(tmp_path)
    app = create_app(_make_settings(tmp_path, data_dir=data_dir, auth_enabled=True))
    create_user(data_dir, username="admin_b", display_name="管理员B", password="AdminBPassword1!", role="admin")

    client_a = TestClient(app)
    client_b = TestClient(app)
    assert client_a.post("/api/v1/auth/login", json={"username": "admin_a", "password": "AdminAPassword1!"}).status_code == 200
    assert client_b.post("/api/v1/auth/login", json={"username": "admin_b", "password": "AdminBPassword1!"}).status_code == 200

    qa_sid = client_a.post(
        "/api/v1/agent/sessions",
        json={"scopes": [{"domain_id": "lfp", "module_id": "M2"}], "title": "附件阅读器验证"},
    ).json()["session"]["session_id"]

    up = client_a.post(
        "/api/v1/agent/attachments",
        data={"qa_session_id": qa_sid},
        files={
            "file": (
                "calcination_notes.md",
                b"# Calcination\n\nCarbon-coated LiFePO4 was sintered at 735 C for 10 h under argon.\n\nDischarge capacity reached 163.4 mAh/g.",
                "text/markdown",
            )
        },
    )
    assert up.status_code == 201
    att_id = up.json()["attachment"]["attachment_id"]
    assert att_id.startswith("UPL_")

    # Owner gets HTTP 200 with parsed blocks and highlighted quote
    r_ok = client_a.get(
        f"/api/v1/domains/lfp/literature/{att_id}",
        params={"session_id": qa_sid, "quote": "sintered at 735 C for 10 h under argon"},
    )
    assert r_ok.status_code == 200, r_ok.text
    body = r_ok.json()
    assert body["source_id"] == att_id
    assert body["readable"] is True
    assert body["has_parsed_text"] is True
    assert len(body["blocks"]) >= 1
    assert any("735 C" in str(b.get("text", "")) for b in body["blocks"])
    assert body["target_block_index"] is not None

    # Cross-account access strictly blocked with HTTP 403
    r_forbid = client_b.get(
        f"/api/v1/domains/lfp/literature/{att_id}",
        params={"session_id": qa_sid},
    )
    assert r_forbid.status_code == 403


def test_p1_5_stale_qadraft_ttl_sweep_preserves_fresh_and_persisted(tmp_path: Path):
    """P1-5: Lazy TTL sweep removes stale `qadraft_*` directories while keeping fresh drafts and persisted `chat_*`."""
    import os
    import time

    from workbench.qa_engine.qa_attachments import (
        save_qa_attachment,
        sweep_stale_draft_qa_attachments,
    )

    data_dir, _actor = _setup_temp_data_repo(tmp_path)
    save_qa_attachment(
        data_dir=data_dir, owner_key="local", qa_session_id="qadraft_stale01", filename="old.txt", content=b"old draft"
    )
    save_qa_attachment(
        data_dir=data_dir, owner_key="local", qa_session_id="qadraft_fresh02", filename="new.txt", content=b"fresh draft"
    )
    save_qa_attachment(
        data_dir=data_dir, owner_key="local", qa_session_id="chat_persisted03", filename="keep.txt", content=b"persisted"
    )

    stale_dir = get_qa_attachments_dir(data_dir, "local", "qadraft_stale01", create=False)
    fresh_dir = get_qa_attachments_dir(data_dir, "local", "qadraft_fresh02", create=False)
    persisted_dir = get_qa_attachments_dir(data_dir, "local", "chat_persisted03", create=False)

    old_ts = time.time() - (14 * 3600)
    for folder in (stale_dir, persisted_dir):
        for p in folder.rglob("*"):
            os.utime(p, (old_ts, old_ts))
        os.utime(folder, (old_ts, old_ts))

    removed = sweep_stale_draft_qa_attachments(data_dir, max_age_seconds=12 * 3600)
    assert removed == 1
    assert not stale_dir.exists()
    assert fresh_dir.is_dir()
    assert persisted_dir.is_dir()


def test_p2_1_streaming_upload_size_limit_aborts_without_full_read(tmp_path: Path, monkeypatch):
    """P2-1: Chunked upload reader aborts immediately with HTTP 413 when exceeding limit without buffering full payload."""
    import asyncio
    from fastapi import HTTPException
    import pytest

    from workbench.api.common import read_upload_stream_limited
    import workbench.api.qa_attachment_routes as qa_att_routes

    class _CountingUpload:
        def __init__(self, total_chunks: int, chunk_bytes: int):
            self.total_chunks = total_chunks
            self.chunk_bytes = chunk_bytes
            self.chunks_read = 0

        async def read(self, size: int = -1) -> bytes:
            if self.chunks_read >= self.total_chunks:
                return b""
            self.chunks_read += 1
            return b"A" * (self.chunk_bytes if size < 0 else min(size, self.chunk_bytes))

    fake = _CountingUpload(total_chunks=200, chunk_bytes=64 * 1024)
    with pytest.raises(HTTPException) as exc_info:
        asyncio.run(read_upload_stream_limited(fake, max_bytes=128 * 1024, chunk_size=64 * 1024))
    assert exc_info.value.status_code == 413
    assert fake.chunks_read <= 3  # Aborted immediately upon crossing 128 KiB, never read all 200 chunks!

    # HTTP endpoint enforcement
    data_dir, _actor = _setup_temp_data_repo(tmp_path)
    app = create_app(_make_settings(tmp_path, data_dir=data_dir, auth_enabled=False))
    client = TestClient(app)
    monkeypatch.setattr(qa_att_routes, "MAX_AGENT_ATTACHMENT_BYTES", 1024)
    res = client.post(
        "/api/v1/agent/attachments",
        data={"qa_session_id": "qadraft_sizetest"},
        files={"file": ("big.txt", b"X" * 4096, "text/plain")},
    )
    assert res.status_code == 413


def test_p2_2_member_whitelisted_model_override_works_and_rejects_unlisted(tmp_path: Path):
    """P2-2: Non-admin member cannot mutate global config (403), but per-turn whitelisted model_id works & unlisted returns 422."""
    data_dir, _actor = _setup_temp_data_repo(tmp_path)
    app = create_app(_make_settings(tmp_path, data_dir=data_dir, auth_enabled=True))
    create_user(data_dir, username="member_c", display_name="成员C", password="MemberCPassword1!", role="member")

    client_m = TestClient(app)
    assert client_m.post("/api/v1/auth/login", json={"username": "member_c", "password": "MemberCPassword1!"}).status_code == 200

    # Global config mutation remains admin-only
    assert client_m.put("/api/v1/agent/config", json={"mode": "offline"}).status_code == 403

    # QA chat rejects arbitrary unlisted model_id with HTTP 422
    bad_qa = client_m.post(
        "/api/v1/agent/chat",
        json={
            "messages": [{"role": "user", "content": "测试"}],
            "scopes": [{"domain_id": "lfp", "module_id": "M2"}],
            "model_id": "attacker:http://evil.invalid/model",
        },
    )
    assert bad_qa.status_code == 422

    # QA chat accepts whitelisted `offline` model_id for member role and runs cleanly
    ok_qa = client_m.post(
        "/api/v1/agent/chat",
        json={
            "messages": [{"role": "user", "content": "磷酸铁锂碳包覆是什么？"}],
            "scopes": [{"domain_id": "lfp", "module_id": "M2"}],
            "model_id": "offline",
        },
    )
    assert ok_qa.status_code == 200
    assert "event: done" in ok_qa.text

    # Builder turn stream rejects unlisted model_id with HTTP 422 before spawning stream
    bld_sid = client_m.post(
        "/api/v1/extraction/sessions",
        json={"mode": "incremental", "domain_id": "lfp", "target_module_id": "M2"},
    ).json()["session"]["session_id"]
    bad_bld = client_m.post(
        f"/api/v1/extraction/sessions/{bld_sid}/messages/stream",
        json={"content": "hello", "model_id": "unlisted:evil-model"},
    )
    assert bad_bld.status_code == 422

    ok_bld = client_m.post(
        f"/api/v1/extraction/sessions/{bld_sid}/messages/stream",
        json={"content": "测试离线模型切换", "model_id": "offline", "stub_mode": True},
    )
    assert ok_bld.status_code == 200
    assert "event: done" in ok_bld.text
