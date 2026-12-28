import { useState, type DragEvent, type FormEvent } from 'react'
import { toApiError } from '../../api/client'
import { downloadTemplate, useUploadMatch } from '../../api/imports'
import type { FileIssue } from '../../api/types'
import { Button } from '../../components/ui/Button'
import { Card } from '../../components/ui/Card'
import { TextField } from '../../components/ui/TextField'
import { ImportError } from './ImportError'
import { SeasonField } from './SeasonField'
import type { ImportTarget } from './target'

const MAX_MB = 50

/** The reason why a file cannot be sent (UC-05 E1), or undefined. */
function fileProblem(file: File | undefined) {
  if (!file) return 'Choose a file.'
  if (!/\.(csv|json)$/i.test(file.name)) return `${file.name} is not a CSV or JSON file.`
  if (file.size > MAX_MB * 1024 * 1024) return `${file.name} is larger than ${MAX_MB} MB.`
}

const NO_DETAILS = { home_team: '', away_team: '', match_date: '' }

/** Uploads a match in the template (UC-05). */
export function UploadImport({ membership, season, onStarted }: ImportTarget) {
  const [file, setFile] = useState<File>()
  const [details, setDetails] = useState(NO_DETAILS)
  const [seasonId, setSeasonId] = useState<string>()
  const [isSubmitted, setIsSubmitted] = useState(false)
  const [isDragging, setIsDragging] = useState(false)
  const [templateError, setTemplateError] = useState<unknown>()
  const upload = useUploadMatch()

  const home = details.home_team.trim()
  const away = details.away_team.trim()
  const problems = {
    file: fileProblem(file),
    home_team: home ? undefined : 'Enter the home team.',
    away_team: !away ? 'Enter the away team.' : away === home ? 'Enter two different teams.' : undefined,
    match_date: details.match_date ? undefined : 'Enter the date.',
  }
  // A wrong file is reported at once, a missing value only after the first try.
  const shownFileProblem = file || isSubmitted ? problems.file : undefined
  const rejected = upload.error ? toApiError(upload.error) : undefined

  function chooseFile(chosen: File | undefined) {
    if (!chosen) return
    setFile(chosen)
    upload.reset()
  }

  function handleDrop(event: DragEvent) {
    event.preventDefault()
    setIsDragging(false)
    chooseFile(event.dataTransfer.files[0])
  }

  async function saveTemplate(ending: 'csv' | 'json') {
    setTemplateError(undefined)
    await downloadTemplate(ending).catch(setTemplateError)
  }

  function handleSubmit(event: FormEvent) {
    event.preventDefault()
    setIsSubmitted(true)
    if (!file || Object.values(problems).some(Boolean)) return
    upload.mutate(
      {
        team_id: membership.team_id,
        season_id: seasonId ?? season.season_id,
        home_team: home,
        away_team: away,
        match_date: details.match_date,
        file,
      },
      {
        onSuccess: (job) => {
          setFile(undefined)
          setDetails(NO_DETAILS)
          setIsSubmitted(false)
          onStarted(job)
        },
      },
    )
  }

  const field = (name: keyof typeof NO_DETAILS) => ({
    value: details[name],
    error: isSubmitted ? problems[name] : undefined,
    onChange: (event: { target: { value: string } }) => setDetails({ ...details, [name]: event.target.value }),
  })

  return (
    <Card title="Upload your own file">
      <form noValidate onSubmit={handleSubmit} className="space-y-4">
        <div>
          <label
            onDragOver={(event) => {
              event.preventDefault()
              setIsDragging(true)
            }}
            onDragLeave={() => setIsDragging(false)}
            onDrop={handleDrop}
            className={`block cursor-pointer rounded-lg border-2 border-dashed px-3 py-5 text-center text-sm has-focus-visible:outline-2 has-focus-visible:outline-brand-600 ${
              isDragging ? 'border-brand-600 bg-brand-50' : 'border-line hover:border-brand-600'
            }`}
          >
            <span className="block font-semibold break-words">
              {file ? file.name : 'Drop a CSV or JSON file here, or choose one'}
            </span>
            <span className="block text-xs text-muted">{file ? 'Choose another file' : `Maximum ${MAX_MB} MB`}</span>
            <input
              type="file"
              accept=".csv,.json"
              aria-label="Match file"
              className="sr-only"
              onChange={(event) => {
                chooseFile(event.target.files?.[0])
                // So that the same file can be chosen again after it was corrected.
                event.target.value = ''
              }}
            />
          </label>
          {shownFileProblem && (
            <p role="alert" className="mt-1.5 text-sm text-red-700">
              {shownFileProblem}
            </p>
          )}
          <p className="mt-2 text-xs text-muted">
            Template:{' '}
            {(['csv', 'json'] as const).map((ending) => (
              <button
                key={ending}
                type="button"
                onClick={() => saveTemplate(ending)}
                className="mr-2 font-semibold text-brand-700 hover:underline"
              >
                Download {ending.toUpperCase()}
              </button>
            ))}
          </p>
          {templateError !== undefined && <ImportError error={templateError} />}
        </div>
        <div className="grid grid-cols-2 gap-3">
          <TextField label="Home team" maxLength={99} {...field('home_team')} />
          <TextField label="Away team" maxLength={99} {...field('away_team')} />
        </div>
        <p className="text-xs text-muted">Write the team names as in the file.</p>
        <TextField type="date" label="Date" {...field('match_date')} />
        <SeasonField seasons={membership.seasons} value={seasonId ?? season.season_id} onChange={setSeasonId} />
        {rejected?.issues && file && <Rejected name={file.name} message={rejected.message} issues={rejected.issues} />}
        {rejected && !rejected.issues && <ImportError error={upload.error} />}
        <Button type="submit" className="w-full" disabled={upload.isPending}>
          {upload.isPending ? 'Uploading…' : 'Upload file'}
        </Button>
      </form>
    </Card>
  )
}

/** The problems of a rejected file, row by row (UC-05 A1, FR-07). */
function Rejected({ name, message, issues }: { name: string; message: string; issues: FileIssue[] }) {
  return (
    <div role="alert" className="rounded-lg border border-red-200 bg-red-50 p-3 text-sm text-red-900">
      <p>
        <strong className="break-words">{name} was rejected.</strong> {message} Correct the rows and upload the file
        again.
      </p>
      <div className="mt-2 max-h-64 overflow-auto">
        <table aria-label="Problems of the file" className="w-full text-xs">
          <thead>
            <tr className="text-left">
              {['Row', 'Field', 'Problem'].map((heading) => (
                <th key={heading} scope="col" className="py-1 pr-3 font-semibold">
                  {heading}
                </th>
              ))}
            </tr>
          </thead>
          <tbody>
            {issues.map(({ row, field, message: problem }, index) => (
              <tr key={index} className="border-t border-red-200 align-top">
                <td className="py-1.5 pr-3 tabular-nums">{row ?? '–'}</td>
                <td className="py-1.5 pr-3">{field ?? '–'}</td>
                <td className="py-1.5 break-words">{problem}</td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>
    </div>
  )
}
