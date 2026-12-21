import React, { useEffect, useState } from 'react';
import { apiClient } from '../api/client';
import type { AuthUser } from '../types/ontology';

interface AuthGateScreenProps {
  hasUsers: boolean;
  inviteRequired: boolean;
  onAuthenticated: (user: AuthUser) => void;
}

export const AuthGateScreen: React.FC<AuthGateScreenProps> = ({
  hasUsers,
  inviteRequired,
  onAuthenticated,
}) => {
  const [mode, setMode] = useState<'login' | 'register'>(hasUsers ? 'login' : 'register');
  const [username, setUsername] = useState('');
  const [displayName, setDisplayName] = useState('');
  const [password, setPassword] = useState('');
  const [inviteCode, setInviteCode] = useState('');
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);

  const handleSubmit = async (e: React.FormEvent) => {
    e.preventDefault();
    setError(null);
    setBusy(true);
    try {
      if (mode === 'login') {
        const res = await apiClient.login({ username: username.trim(), password });
        onAuthenticated(res.user);
      } else {
        const res = await apiClient.register({
          username: username.trim(),
          display_name: displayName.trim() || username.trim(),
          password,
          invite_code: inviteCode.trim(),
        });
        onAuthenticated(res.user);
      }
    } catch (err) {
      setError(err instanceof Error ? err.message : '操作失败，请重试');
    } finally {
      setBusy(false);
    }
  };

  return (
    <div
      style={{
        minHeight: '100vh',
        display: 'flex',
        alignItems: 'center',
        justifyContent: 'center',
        padding: '24px',
        background: 'var(--bg-canvas)',
      }}
    >
      <div
        className="modal-card"
        style={{
          width: '100%',
          maxWidth: '420px',
          padding: '28px 28px 24px',
        }}
      >
        <div style={{ marginBottom: '18px' }}>
          <div style={{ fontSize: '18px', fontWeight: 700, color: 'var(--text-primary)' }}>
            行业本体工作台
          </div>
          <div style={{ fontSize: '13px', color: 'var(--text-secondary)', marginTop: '4px' }}>
            {mode === 'login' ? '团队内部账号登录' : '使用团队邀请码注册账号'}
          </div>
        </div>

        {!hasUsers && (
          <div className="banner banner-success" style={{ marginBottom: '14px', fontSize: '12px' }}>
            <span>首次部署：第一个注册的账号将自动成为领域负责人（无需邀请码）。</span>
          </div>
        )}

        <div style={{ display: 'flex', gap: '8px', marginBottom: '16px' }}>
          <button
            type="button"
            className={mode === 'login' ? 'btn-primary' : ''}
            style={{ flex: 1 }}
            onClick={() => {
              setMode('login');
              setError(null);
            }}
          >
            登录
          </button>
          <button
            type="button"
            className={mode === 'register' ? 'btn-primary' : ''}
            style={{ flex: 1 }}
            onClick={() => {
              setMode('register');
              setError(null);
            }}
          >
            邀请码注册
          </button>
        </div>

        <form className="form-grid" onSubmit={(e) => void handleSubmit(e)}>
          <div className="field-group">
            <label className="field-label" htmlFor="auth-username">
              用户名
            </label>
            <input
              id="auth-username"
              type="text"
              autoComplete="username"
              placeholder="英文、数字、下划线或连字符（如 zhangsan）"
              value={username}
              onChange={(e) => setUsername(e.target.value)}
              required
            />
          </div>

          {mode === 'register' && (
            <div className="field-group">
              <label className="field-label" htmlFor="auth-display-name">
                姓名 / 显示名
              </label>
              <input
                id="auth-display-name"
                type="text"
                placeholder="例如：张三（将记录在提案与审校人中）"
                value={displayName}
                onChange={(e) => setDisplayName(e.target.value)}
                required
              />
            </div>
          )}

          <div className="field-group">
            <label className="field-label" htmlFor="auth-password">
              密码
            </label>
            <input
              id="auth-password"
              type="password"
              autoComplete={mode === 'login' ? 'current-password' : 'new-password'}
              placeholder={mode === 'register' ? '至少 8 位' : '请输入密码'}
              value={password}
              onChange={(e) => setPassword(e.target.value)}
              required
              minLength={mode === 'register' ? 8 : 1}
            />
          </div>

          {mode === 'register' && hasUsers && inviteRequired && (
            <div className="field-group">
              <label className="field-label" htmlFor="auth-invite-code">
                团队邀请码
              </label>
              <input
                id="auth-invite-code"
                type="password"
                placeholder="向领域负责人获取团队邀请码"
                value={inviteCode}
                onChange={(e) => setInviteCode(e.target.value)}
                required
              />
            </div>
          )}

          {error && (
            <div className="banner banner-error" style={{ fontSize: '12px' }}>
              <span>{error}</span>
            </div>
          )}

          <button type="submit" className="btn-primary" disabled={busy} style={{ marginTop: '4px' }}>
            {busy ? '提交中…' : mode === 'login' ? '登录进入工作台' : '注册并登录'}
          </button>
        </form>
      </div>
    </div>
  );
};

interface AccountAndTeamModalProps {
  user: AuthUser;
  onClose: () => void;
  onLoggedOut: () => void;
}

export const AccountAndTeamModal: React.FC<AccountAndTeamModalProps> = ({
  user,
  onClose,
  onLoggedOut,
}) => {
  const isAdmin = user.role === 'admin';
  const [tab, setTab] = useState<'account' | 'team'>('account');

  // Password change state
  const [oldPassword, setOldPassword] = useState('');
  const [newPassword, setNewPassword] = useState('');
  const [pwBusy, setPwBusy] = useState(false);
  const [pwMsg, setPwMsg] = useState<string | null>(null);
  const [pwErr, setPwErr] = useState<string | null>(null);

  // Team management state (admin only)
  const [users, setUsers] = useState<AuthUser[]>([]);
  const [teamLoading, setTeamLoading] = useState(false);
  const [teamErr, setTeamErr] = useState<string | null>(null);
  const [teamMsg, setTeamMsg] = useState<string | null>(null);

  const [newUsername, setNewUsername] = useState('');
  const [newDisplayName, setNewDisplayName] = useState('');
  const [newUserPass, setNewUserPass] = useState('');
  const [newUserRole, setNewUserRole] = useState<'member' | 'admin'>('member');
  const [creating, setCreating] = useState(false);

  const loadUsers = async () => {
    if (!isAdmin) return;
    setTeamLoading(true);
    setTeamErr(null);
    try {
      const res = await apiClient.listUsers();
      setUsers(res.users);
    } catch (err) {
      setTeamErr(err instanceof Error ? err.message : '加载成员列表失败');
    } finally {
      setTeamLoading(false);
    }
  };

  useEffect(() => {
    if (tab === 'team' && isAdmin) {
      void loadUsers();
    }
  }, [tab, isAdmin]);

  const handleChangePassword = async (e: React.FormEvent) => {
    e.preventDefault();
    setPwBusy(true);
    setPwMsg(null);
    setPwErr(null);
    try {
      await apiClient.changePassword({ old_password: oldPassword, new_password: newPassword });
      setOldPassword('');
      setNewPassword('');
      setPwMsg('密码已更新。');
    } catch (err) {
      setPwErr(err instanceof Error ? err.message : '修改密码失败');
    } finally {
      setPwBusy(false);
    }
  };

  const handleLogout = async () => {
    try {
      await apiClient.logout();
    } finally {
      onLoggedOut();
    }
  };

  const handleCreateUser = async (e: React.FormEvent) => {
    e.preventDefault();
    setCreating(true);
    setTeamErr(null);
    setTeamMsg(null);
    try {
      await apiClient.createUser({
        username: newUsername.trim(),
        display_name: newDisplayName.trim() || newUsername.trim(),
        password: newUserPass,
        role: newUserRole,
      });
      setNewUsername('');
      setNewDisplayName('');
      setNewUserPass('');
      setNewUserRole('member');
      setTeamMsg('已创建成员账号。');
      await loadUsers();
    } catch (err) {
      setTeamErr(err instanceof Error ? err.message : '创建失败');
    } finally {
      setCreating(false);
    }
  };

  const handleToggleActive = async (target: AuthUser) => {
    setTeamErr(null);
    setTeamMsg(null);
    try {
      await apiClient.updateUser(target.user_id, { is_active: !target.is_active });
      setTeamMsg(`已${target.is_active ? '停用' : '启用'} ${target.display_name}`);
      await loadUsers();
    } catch (err) {
      setTeamErr(err instanceof Error ? err.message : '更新状态失败');
    }
  };

  const handleToggleRole = async (target: AuthUser) => {
    setTeamErr(null);
    setTeamMsg(null);
    const nextRole = target.role === 'admin' ? 'member' : 'admin';
    try {
      await apiClient.updateUser(target.user_id, { role: nextRole });
      setTeamMsg(`已将 ${target.display_name} 调整为 ${nextRole === 'admin' ? '领域负责人' : '成员'}`);
      await loadUsers();
    } catch (err) {
      setTeamErr(err instanceof Error ? err.message : '更新角色失败');
    }
  };

  return (
    <div className="modal-backdrop" onClick={onClose}>
      <div
        className="modal-card"
        style={{ width: '100%', maxWidth: isAdmin && tab === 'team' ? '680px' : '440px' }}
        onClick={(e) => e.stopPropagation()}
      >
        <div
          className="modal-header"
          style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center' }}
        >
          <div>
            <h3 style={{ margin: 0 }}>{user.display_name}</h3>
            <div style={{ fontSize: '12px', color: 'var(--text-secondary)', marginTop: '2px' }}>
              @{user.username} · {isAdmin ? '领域负责人（可配全局模型/发版/管成员）' : '团队成员'}
            </div>
          </div>
          <button type="button" onClick={onClose}>
            关闭
          </button>
        </div>

        {isAdmin && (
          <div style={{ display: 'flex', gap: '8px', margin: '12px 0 16px' }}>
            <button
              type="button"
              className={tab === 'account' ? 'btn-primary' : ''}
              onClick={() => setTab('account')}
            >
              我的账号
            </button>
            <button
              type="button"
              className={tab === 'team' ? 'btn-primary' : ''}
              onClick={() => setTab('team')}
            >
              成员管理
            </button>
          </div>
        )}

        {tab === 'account' && (
          <div style={{ display: 'flex', flexDirection: 'column', gap: '16px', marginTop: '12px' }}>
            <form className="form-grid" onSubmit={(e) => void handleChangePassword(e)}>
              <div className="field-group">
                <label className="field-label" htmlFor="old-pw">
                  当前密码
                </label>
                <input
                  id="old-pw"
                  type="password"
                  value={oldPassword}
                  onChange={(e) => setOldPassword(e.target.value)}
                  required
                />
              </div>
              <div className="field-group">
                <label className="field-label" htmlFor="new-pw">
                  新密码（至少 8 位）
                </label>
                <input
                  id="new-pw"
                  type="password"
                  value={newPassword}
                  onChange={(e) => setNewPassword(e.target.value)}
                  minLength={8}
                  required
                />
              </div>
              {pwErr && (
                <div className="banner banner-error" style={{ fontSize: '12px' }}>
                  <span>{pwErr}</span>
                </div>
              )}
              {pwMsg && (
                <div className="banner banner-success" style={{ fontSize: '12px' }}>
                  <span>{pwMsg}</span>
                </div>
              )}
              <div style={{ display: 'flex', justifyContent: 'space-between', gap: '8px' }}>
                <button type="submit" className="btn-primary" disabled={pwBusy}>
                  {pwBusy ? '保存中…' : '修改密码'}
                </button>
                <button type="button" onClick={() => void handleLogout()}>
                  退出登录
                </button>
              </div>
            </form>
          </div>
        )}

        {tab === 'team' && isAdmin && (
          <div style={{ display: 'flex', flexDirection: 'column', gap: '14px' }}>
            {teamErr && (
              <div className="banner banner-error" style={{ fontSize: '12px' }}>
                <span>{teamErr}</span>
              </div>
            )}
            {teamMsg && (
              <div className="banner banner-success" style={{ fontSize: '12px' }}>
                <span>{teamMsg}</span>
              </div>
            )}

            <div style={{ maxHeight: '240px', overflowY: 'auto', border: '1px solid var(--line)', borderRadius: '6px' }}>
              {teamLoading ? (
                <div style={{ padding: '12px', fontSize: '12px', color: 'var(--text-secondary)' }}>
                  加载成员列表中…
                </div>
              ) : (
                <table style={{ width: '100%', borderCollapse: 'collapse', fontSize: '12px' }}>
                  <thead>
                    <tr style={{ textAlign: 'left', borderBottom: '1px solid var(--line)' }}>
                      <th style={{ padding: '8px' }}>成员</th>
                      <th style={{ padding: '8px' }}>角色</th>
                      <th style={{ padding: '8px' }}>状态</th>
                      <th style={{ padding: '8px', textAlign: 'right' }}>操作</th>
                    </tr>
                  </thead>
                  <tbody>
                    {users.map((u) => (
                      <tr key={u.user_id} style={{ borderBottom: '1px solid var(--line)' }}>
                        <td style={{ padding: '8px' }}>
                          <strong>{u.display_name}</strong>{' '}
                          <span style={{ color: 'var(--text-secondary)' }}>@{u.username}</span>
                        </td>
                        <td style={{ padding: '8px' }}>
                          <span className="tag">{u.role === 'admin' ? '领域负责人' : '成员'}</span>
                        </td>
                        <td style={{ padding: '8px' }}>{u.is_active ? '正常' : '已停用'}</td>
                        <td style={{ padding: '8px', textAlign: 'right', whiteSpace: 'nowrap' }}>
                          <button
                            type="button"
                            style={{ marginRight: '6px', fontSize: '11px', padding: '2px 8px' }}
                            onClick={() => void handleToggleRole(u)}
                          >
                            {u.role === 'admin' ? '设为成员' : '设为领域负责人'}
                          </button>
                          <button
                            type="button"
                            style={{ fontSize: '11px', padding: '2px 8px' }}
                            onClick={() => void handleToggleActive(u)}
                          >
                            {u.is_active ? '停用' : '启用'}
                          </button>
                        </td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              )}
            </div>

            <form
              className="form-grid"
              onSubmit={(e) => void handleCreateUser(e)}
              style={{
                borderTop: '1px solid var(--line)',
                paddingTop: '12px',
              }}
            >
              <div style={{ fontSize: '12px', fontWeight: 600 }}>手动新建成员账号</div>
              <div style={{ display: 'grid', gridTemplateColumns: '1fr 1fr', gap: '8px' }}>
                <input
                  type="text"
                  placeholder="用户名（如 lisi）"
                  value={newUsername}
                  onChange={(e) => setNewUsername(e.target.value)}
                  required
                />
                <input
                  type="text"
                  placeholder="显示姓名（如 李四）"
                  value={newDisplayName}
                  onChange={(e) => setNewDisplayName(e.target.value)}
                  required
                />
                <input
                  type="password"
                  placeholder="初始密码（至少 8 位）"
                  value={newUserPass}
                  onChange={(e) => setNewUserPass(e.target.value)}
                  minLength={8}
                  required
                />
                <select
                  value={newUserRole}
                  onChange={(e) => setNewUserRole(e.target.value as 'member' | 'admin')}
                >
                  <option value="member">成员（问答 / 建本体 / 提草案）</option>
                  <option value="admin">领域负责人（含模型配置、治理与发版审批）</option>
                </select>
              </div>
              <button type="submit" className="btn-primary" disabled={creating}>
                {creating ? '创建中…' : '创建账号'}
              </button>
            </form>
          </div>
        )}
      </div>
    </div>
  );
};
