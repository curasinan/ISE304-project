/// <reference types="vite/client" />

interface ImportMetaEnv {
  readonly VITE_ENABLE_MOCKS?: string
  readonly VITE_API_URL?: string
  readonly VITE_MOCK_ASSISTANT?: string
  readonly VITE_GRAFANA_URL?: string
  readonly VITE_LANGFUSE_URL?: string
}
