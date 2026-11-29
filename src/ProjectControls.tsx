import { useEffect, useState, type FormEvent } from 'react'
import { LuFolderOpen as FolderOpen, LuPlus as Plus } from 'react-icons/lu'
import { createProject, listProjectEdits, listProjects, readActiveProject, type ImageEdit, type Project } from './projects'

export function ProjectPicker({ selected, saving, onSelect, onSavingChange }: {
  selected: Project | null
  saving: boolean
  onSelect: (project: Project | null) => void
  onSavingChange: (saving: boolean) => void
}) {
  const [projects, setProjects] = useState<Project[] | null>(null)
  const [loadError, setLoadError] = useState('')
  const [attempt, setAttempt] = useState(0)
  const [creating, setCreating] = useState(false)
  const [name, setName] = useState('')
  const [createError, setCreateError] = useState('')

  useEffect(() => {
    const controller = new AbortController()
    listProjects(controller.signal).then((loaded) => {
      if (controller.signal.aborted) return
      setProjects(loaded)
      const savedId = readActiveProject()
      onSelect(loaded.find(({ id }) => id === savedId) ?? null)
    }).catch((error) => {
      if (!controller.signal.aborted) setLoadError(error.message)
    })
    return () => controller.abort()
  }, [attempt, onSelect])

  async function submitProject(event: FormEvent<HTMLFormElement>) {
    event.preventDefault()
    if (saving || !name.trim()) return
    onSavingChange(true)
    setCreateError('')
    try {
      const project = await createProject(name)
      setProjects((current) => [...(current ?? []), project].sort((a, b) => a.name.localeCompare(b.name)))
      onSelect(project)
      setCreating(false)
      setName('')
    } catch (error) {
      setCreateError(error instanceof Error ? error.message : 'Could not create the project.')
    } finally {
      onSavingChange(false)
    }
  }

  return (
    <div className="project-controls">
      <label className="project-field">
        <span><FolderOpen size={15} aria-hidden="true" /> Project</span>
        <select className="field" value={selected?.id ?? ''} disabled={!projects || saving}
          onChange={(event) => onSelect(projects?.find(({ id }) => id === event.target.value) ?? null)}>
          <option value="">{!projects && !loadError ? 'Loading projects…' : 'No project selected'}</option>
          {projects?.map((project) => <option key={project.id} value={project.id}>{project.name}</option>)}
        </select>
      </label>
      <button className="button button-secondary" type="button" disabled={!projects || creating}
        onClick={() => setCreating(true)}>
        <Plus size={15} aria-hidden="true" /> New project
      </button>
      {loadError && (
        <div className="project-feedback" role="alert">
          {loadError}{' '}
          <button className="text-accent hover:underline" type="button" onClick={() => {
            setLoadError('')
            setAttempt((current) => current + 1)
          }}>Try again</button>
        </div>
      )}
      {creating && (
        <form className="project-form" onSubmit={submitProject}>
          <input className="field" aria-label="Project name" placeholder="Project name" value={name}
            autoFocus required maxLength={64} disabled={saving}
            onChange={(event) => setName(event.target.value)} />
          <button className="button button-primary" disabled={saving || !name.trim()}>Create project</button>
          <button className="button button-secondary" type="button" disabled={saving} onClick={() => {
            setCreating(false)
            setName('')
            setCreateError('')
          }}>Cancel</button>
          {createError && <p className="project-feedback" role="alert">{createError}</p>}
        </form>
      )}
    </div>
  )
}

export function ProjectEditPicker({ project, selected, recent, onSelect }: {
  project: Project
  selected: ImageEdit | null
  recent: ImageEdit | null
  onSelect: (edit: ImageEdit | null) => void
}) {
  const [edits, setEdits] = useState<ImageEdit[] | null>(null)
  const [loadError, setLoadError] = useState('')
  const [attempt, setAttempt] = useState(0)
  const recentId = recent?.id
  const options = recent ? [recent, ...(edits ?? []).filter(({ id }) => id !== recent.id)] : edits ?? []

  useEffect(() => {
    const controller = new AbortController()
    listProjectEdits(project.id, controller.signal).then((loaded) => {
      if (!controller.signal.aborted) {
        setEdits(loaded)
        setLoadError('')
      }
    }).catch((error) => {
      if (!controller.signal.aborted) setLoadError(error.message)
    })
    return () => controller.abort()
  }, [attempt, project.id, recentId])

  return (
    <div className="project-controls">
      <label className="project-field">
        <span>Saved edits</span>
        <select className="field" value={selected?.id ?? ''} disabled={!options.length}
          onChange={(event) => onSelect(options.find(({ id }) => id === event.target.value) ?? null)}>
          <option value="">{options.length ? 'Library preview' : loadError ? 'Edits unavailable' : edits ? 'No saved edits' : 'Loading edits…'}</option>
          {options.map((edit) => <option key={edit.id} value={edit.id}>{edit.name}</option>)}
        </select>
      </label>
      {loadError && (
        <div className="project-feedback" role="alert">
          {loadError}{' '}
          <button className="text-accent hover:underline" type="button" onClick={() => {
            setLoadError('')
            setAttempt((current) => current + 1)
          }}>Try again</button>
        </div>
      )}
    </div>
  )
}
