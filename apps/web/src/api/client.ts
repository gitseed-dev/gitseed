import { agentsApi, skillsApi } from './agents'
import { authApi, usersApi } from './auth'
import { backendsApi } from './backends'
import {
  ApiError,
  type HealthCheckResponse,
  type RequestOptions,
  isValidUser,
  request,
  setOnUnauthorized,
  systemApi,
} from './http'
import { policiesApi, settingsApi } from './policies'
import { localWorkspacesApi, projectsApi } from './projects'
import { routinesApi } from './routines'
import { activityApi, runsApi } from './runs'
import { receiptsApi, seedsApi } from './seeds'
import { sessionsApi } from './sessions'

export {
  ApiError,
  type HealthCheckResponse,
  type RequestOptions,
  isValidUser,
  request,
  setOnUnauthorized,
}

export const api = {
  system: systemApi,
  auth: authApi,
  users: usersApi,
  projects: projectsApi,
  sessions: sessionsApi,
  receipts: receiptsApi,
  localWorkspaces: localWorkspacesApi,
  seeds: seedsApi,
  runs: runsApi,
  backends: backendsApi,
  agents: agentsApi,
  skills: skillsApi,
  policies: policiesApi,
  settings: settingsApi,
  activity: activityApi,
  routines: routinesApi,
}
