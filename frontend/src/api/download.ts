import { api } from './client'

/** Saves a file of the API; its paths need the token of the user, so a plain link does not work. */
export async function downloadFile(path: string, type: string, fallbackName: string) {
  const { data, headers } = await api.get<ArrayBuffer>(path, { responseType: 'arraybuffer' })
  const name = /filename="([^"]+)"/.exec(String(headers['content-disposition']))?.[1]
  const url = URL.createObjectURL(new Blob([data], { type }))
  const link = document.createElement('a')
  link.href = url
  link.download = name ?? fallbackName
  link.click()
  // Later, because some browsers read the file only after the click.
  setTimeout(() => URL.revokeObjectURL(url), 60_000)
}
