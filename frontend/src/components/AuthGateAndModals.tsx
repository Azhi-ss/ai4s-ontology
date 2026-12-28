import React, { useEffect, useState } from 'react';
import { apiClient } from '../api/client';
import type { AuthUser } from '../types/ontology';
import { BrandLogo } from './BrandLogo';
import { ChromeIconButton, CloseModalIcon } from './common/ChromeIconButtons';

const EyeIcon: React.FC = () => (
  <svg viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="1.75" strokeLinecap="round" strokeLinejoin="round" aria-hidden="true">
    <path d="M2.25 12s3.75-6.75 9.75-6.75S21.75 12 21.75 12s-3.75 6.75-9.75 6.75S2.25 12 2.25 12Z" />
    <circle cx="12" cy="12" r="3" />
  </svg>
);

const EyeOffIcon: React.FC = () => (
  <svg viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="1.75" strokeLinecap="round" strokeLinejoin="round" aria-hidden="true">
    <path d="M3 3l18 18" />
    <path d="M10.58 10.58a2.5 2.5 0 0 0 3.54 3.54" />
    <path d="M9.88 5.09A9.77 9.77 0 0 1 12 4.88c6 0 9.75 7.12 9.75 7.12a16.8 16.8 0 0 1-3.19 4.22" />
    <path d="M6.61 6.61A16.7 16.7 0 0 0 2.25 12s3.75 7.12 9.75 7.12a9.6 9.6 0 0 0 4.39-1.05" />
  </svg>
);

const AlertIcon: React.FC = () => (
  <svg className="auth-error-icon" viewBox="0 0 20 20" fill="none" stroke="currentColor" strokeWidth="1.75" strokeLinecap="round" strokeLinejoin="round" aria-hidden="true">
    <circle cx="10" cy="10" r="8" />
    <line x1="10" y1="6.5" x2="10" y2="10.5" />
    <circle cx="10" cy="13.5" r="0.6" fill="currentColor" stroke="none" />
  </svg>
);

interface AuthGateScreenProps {
  onAuthenticated: (user: AuthUser) => void;
}

export const AuthGateScreen: React.FC<AuthGateScreenProps> = ({
  onAuthenticated,
}) => {
  const [username, setUsername] = useState('');
  const [password, setPassword] = useState('');
  const [showPassword, setShowPassword] = useState(false);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);

  const handleSubmit = async (e: React.FormEvent) => {
    e.preventDefault();
    if (busy) return;
    setError(null);
    setBusy(true);
    try {
      const res = await apiClient.login({ username: username.trim(), password });
      onAuthenticated(res.user);
    } catch (err) {
      setError(err instanceof Error ? err.message : '登录失败，请检查用户名与密码后重试');
    } finally {
      setBusy(false);
    }
  };

  return (
    <main className="auth-gate-page" data-testid="auth-gate-screen">
      <div className="auth-gate-frame">
        <section className="auth-card" aria-labelledby="auth-brand-heading">
          <header className="auth-brand-header">
            <div className="auth-logo-badge">
              <BrandLogo size={46} decorative />
            </div>
            <h1 id="auth-brand-heading" className="auth-brand-title">
              AI4S Ontology
            </h1>
            <p className="auth-brand-subtitle">科学智能领域本体构建与演进平台</p>
            <div className="auth-divider" aria-hidden="true" />
          </header>

          <form className="auth-form" onSubmit={(e) => void handleSubmit(e)}>
            <div className="auth-field">
              <label className="auth-field-label" htmlFor="auth-username">
                用户名
              </label>
              <input
                id="auth-username"
                className="auth-input"
                type="text"
                autoComplete="username"
                autoFocus
                placeholder="请输入团队账号用户名"
                value={username}
                onChange={(e) => setUsername(e.target.value)}
                disabled={busy}
                required
              />
            </div>

            <div className="auth-field">
              <label className="auth-field-label" htmlFor="auth-password">
                密码
              </label>
              <div className="auth-password-wrap">
                <input
                  id="auth-password"
                  className="auth-input"
                  type={showPassword ? 'text' : 'password'}
                  autoComplete="current-password"
                  placeholder="请输入密码"
                  value={password}
                  onChange={(e) => setPassword(e.target.value)}
                  disabled={busy}
                  required
                  minLength={1}
                />
                <button
                  type="button"
                  className="auth-password-toggle"
                  aria-label={showPassword ? '隐藏密码' : '显示密码'}
                  aria-pressed={showPassword}
                  title={showPassword ? '隐藏密码' : '显示密码'}
                  onClick={() => setShowPassword((prev) => !prev)}
                  disabled={busy}
                >
                  {showPassword ? <EyeOffIcon /> : <EyeIcon />}
                </button>
              </div>
            </div>

            {error && (
              <div className="auth-error-banner" role="alert">
                <AlertIcon />
                <span>{error}</span>
              </div>
            )}

            <button
              type="submit"
              className="btn-primary auth-submit-btn"
              data-testid="auth-login-submit"
              disabled={busy}
            >
              {busy ? '正在登录…' : '登录'}
            </button>
          </form>

          <footer className="auth-card-footer">
            受控访问 · 请使用已授权的团队账号登录
          </footer>
        </section>
      </div>
    </main>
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
        className={`modal-card account-modal-card ${isAdmin && tab === 'team' ? 'is-wide' : ''}`}
        onClick={(e) => e.stopPropagation()}
      >
        <div className="account-modal-header">
          <div>
            <div className="account-modal-eyebrow">AI4S Ontology · 账号与团队</div>
            <h3>{user.display_name}</h3>
            <div className="account-modal-meta">
              @{user.username} · {isAdmin ? '领域负责人（可配全局模型/发版/管成员）' : '团队成员'}
            </div>
          </div>
          <ChromeIconButton
            label="关闭"
            title="关闭账号与团队弹窗"
            icon={<CloseModalIcon size={16} />}
            onClick={onClose}
          />
        </div>

        {isAdmin && (
          <div className="account-modal-tabs">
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
          <div className="account-modal-section">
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
                <div className="banner banner-error">
                  <span>{pwErr}</span>
                </div>
              )}
              {pwMsg && (
                <div className="banner banner-success">
                  <span>{pwMsg}</span>
                </div>
              )}
              <div className="account-modal-actions">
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
          <div className="account-modal-section">
            {teamErr && (
              <div className="banner banner-error">
                <span>{teamErr}</span>
              </div>
            )}
            {teamMsg && (
              <div className="banner banner-success">
                <span>{teamMsg}</span>
              </div>
            )}

            <div className="account-team-table-wrap">
              {teamLoading ? (
                <div className="meta-text" style={{ padding: '12px' }}>
                  加载成员列表中…
                </div>
              ) : (
                <table className="account-team-table">
                  <thead>
                    <tr>
                      <th>成员</th>
                      <th>角色</th>
                      <th>状态</th>
                      <th className="is-actions">操作</th>
                    </tr>
                  </thead>
                  <tbody>
                    {users.map((u) => (
                      <tr key={u.user_id}>
                        <td>
                          <strong>{u.display_name}</strong>{' '}
                          <span className="meta-text">@{u.username}</span>
                        </td>
                        <td>
                          <span className="tag">{u.role === 'admin' ? '领域负责人' : '成员'}</span>
                        </td>
                        <td>{u.is_active ? '正常' : '已停用'}</td>
                        <td className="is-actions">
                          <button
                            type="button"
                            className="account-inline-btn"
                            onClick={() => void handleToggleRole(u)}
                          >
                            {u.role === 'admin' ? '设为成员' : '设为领域负责人'}
                          </button>
                          <button
                            type="button"
                            className="account-inline-btn"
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
              className="form-grid account-create-form"
              onSubmit={(e) => void handleCreateUser(e)}
            >
              <div className="field-label">手动新建成员账号</div>
              <div className="account-create-grid">
                <div className="field-group">
                  <label className="field-label" htmlFor="account-create-username">
                    用户名
                  </label>
                  <input
                    id="account-create-username"
                    type="text"
                    placeholder="用户名（如 lisi）"
                    autoComplete="username"
                    value={newUsername}
                    onChange={(e) => setNewUsername(e.target.value)}
                    required
                  />
                </div>
                <div className="field-group">
                  <label className="field-label" htmlFor="account-create-display-name">
                    显示姓名
                  </label>
                  <input
                    id="account-create-display-name"
                    type="text"
                    placeholder="显示姓名（如 李四）"
                    autoComplete="name"
                    value={newDisplayName}
                    onChange={(e) => setNewDisplayName(e.target.value)}
                    required
                  />
                </div>
                <div className="field-group">
                  <label className="field-label" htmlFor="account-create-password">
                    初始密码
                  </label>
                  <input
                    id="account-create-password"
                    type="password"
                    placeholder="初始密码（至少 8 位）"
                    autoComplete="new-password"
                    value={newUserPass}
                    onChange={(e) => setNewUserPass(e.target.value)}
                    minLength={8}
                    required
                  />
                </div>
                <div className="field-group">
                  <label className="field-label" htmlFor="account-create-role">
                    账号角色
                  </label>
                  <select
                    id="account-create-role"
                    value={newUserRole}
                    onChange={(e) => setNewUserRole(e.target.value as 'member' | 'admin')}
                  >
                    <option value="member">成员（问答 / 建本体 / 提草案）</option>
                    <option value="admin">领域负责人（含模型配置、治理与发版审批）</option>
                  </select>
                </div>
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
