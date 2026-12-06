import type {
  InvitePreview,
  OrgRole,
  PersonalAccessToken,
  PersonalAccessTokenCreated,
  User,
  UserInviteCreated,
  UserPreferences,
} from '../types'
import { ApiError, isValidUser, request } from './http'

export const authApi = {
  me: async (): Promise<User> => {
    const data = await request<unknown>('/api/v1/auth/me', { skipUnauthorizedHook: true })
    if (!isValidUser(data)) {
      throw new ApiError(500, 'Invalid user payload from /api/v1/auth/me')
    }
    return data
  },
  login: async (email: string, password: string): Promise<User> => {
    const data = await request<unknown>('/api/v1/auth/login', {
      method: 'POST',
      body: { email, password },
      skipUnauthorizedHook: true,
    })
    if (!isValidUser(data)) {
      throw new ApiError(500, 'Invalid response from control plane server.')
    }
    return data
  },
  logout: () =>
    request<void>('/api/v1/auth/logout', {
      method: 'POST',
      skipUnauthorizedHook: true,
    }),
  changePassword: (currentPassword: string, newPassword: string) =>
    request<void>('/api/v1/auth/change-password', {
      method: 'POST',
      body: { current_password: currentPassword, new_password: newPassword },
    }),
  previewInvite: (token: string) =>
    request<InvitePreview>(`/api/v1/auth/invite?token=${encodeURIComponent(token)}`, {
      skipUnauthorizedHook: true,
    }),
  acceptInvite: (payload: { token: string; password: string; preferred_name?: string | null }) =>
    request<User>('/api/v1/auth/accept-invite', {
      method: 'POST',
      body: payload,
      skipUnauthorizedHook: true,
    }),
  listTokens: () => request<PersonalAccessToken[]>('/api/v1/auth/tokens'),
  createToken: (name: string, expiresInDays?: number) =>
    request<PersonalAccessTokenCreated>('/api/v1/auth/tokens', {
      method: 'POST',
      body: { name, expires_in_days: expiresInDays },
    }),
  revokeToken: (tokenId: string) =>
    request<void>(`/api/v1/auth/tokens/${encodeURIComponent(tokenId)}`, {
      method: 'DELETE',
    }),
}

export const usersApi = {
  list: (limit = 100, offset = 0) =>
    request<User[]>(`/api/v1/users?limit=${limit}&offset=${offset}`),
  get: (userId: string) => request<User>(`/api/v1/users/${encodeURIComponent(userId)}`),
  invite: (payload: { email: string; name: string; org_role?: OrgRole }) =>
    request<UserInviteCreated>('/api/v1/users/invite', {
      method: 'POST',
      body: payload,
    }),
  reinvite: (userId: string) =>
    request<UserInviteCreated>(`/api/v1/users/${encodeURIComponent(userId)}/reinvite`, {
      method: 'POST',
    }),
  update: (
    userId: string,
    payload: {
      name?: string
      preferred_name?: string | null
      org_role?: OrgRole
      preferences?: UserPreferences
    }
  ) =>
    request<User>(`/api/v1/users/${encodeURIComponent(userId)}`, {
      method: 'PATCH',
      body: payload,
    }),
  suspend: (userId: string) =>
    request<User>(`/api/v1/users/${encodeURIComponent(userId)}/suspend`, {
      method: 'POST',
    }),
  reactivate: (userId: string) =>
    request<User>(`/api/v1/users/${encodeURIComponent(userId)}/reactivate`, {
      method: 'POST',
    }),
  delete: (userId: string) =>
    request<void>(`/api/v1/users/${encodeURIComponent(userId)}`, {
      method: 'DELETE',
    }),
}

