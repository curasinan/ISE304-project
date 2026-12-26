const KEY = 'tacticlens.token'

export function getToken() {
  return sessionStorage.getItem(KEY) ?? localStorage.getItem(KEY)
}

/** Keeps the token after the browser is closed only when `remember` is set. */
export function saveToken(token: string, remember: boolean) {
  clearToken()
  const storage = remember ? localStorage : sessionStorage
  storage.setItem(KEY, token)
}

export function clearToken() {
  sessionStorage.removeItem(KEY)
  localStorage.removeItem(KEY)
}
