import { useEffect, useRef, useState, type FormEvent } from 'react'
import { LuPlus as Plus } from 'react-icons/lu'
import { createProject, listProjectEdits, listProjects, readActiveProject, type ImageEdit, type Project } from './projects'

export function ProjectPicker({ selected, disabled, saving, onSavingChange, onSelect, onCreated }: {
  selected: Project | null
  disabled: boolean
  saving: boolean
  onSavingChange: (saving: boolean) => void
  onSelect: (project: Project | null) => void
  onCreated: (project: Project) => void
}) {
  const [projects, setProjects] = useState<Project[] | null>(null)
  const [loadError, setLoadError] = useState('')
  const [attempt, setAttempt] = useState(0)
  const [creating, setCreating] = useState(false)
  const [name, setName] = useState('')
  const [createError, setCreateError] = useState('')
  const createButton = useRef<HTMLButtonElement>(null)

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

  useEffect(() => {
    if (selected) setProjects(current => current && !current.some(p => p.id === selected.id)
      ? [...current, selected].sort((a, b) => a.name.localeCompare(b.name)) : current)
  }, [selected])

  function closeCreateForm() {
    setCreating(false)
    setName('')
    setCreateError('')
    createButton.current?.focus()
  }

  async function submitProject(event: FormEvent<HTMLFormElement>) {
    event.preventDefault()
    if (saving || disabled || !name.trim()) return
    onSavingChange(true)
    setCreateError('')
    try {
      const project = await createProject(name)
      setProjects((current) => [...(current ?? []), project].sort((a, b) => a.name.localeCompare(b.name)))
      onCreated(project)
      closeCreateForm()
    } catch (error) {
      setCreateError(error instanceof Error ? error.message : 'Could not create the project.')
    } finally {
      onSavingChange(false)
    }
  }

  return (
    <div className="project-picker" onKeyDown={(event) => {
      if (event.key === 'Escape' && creating && !saving) closeCreateForm()
    }}>
      <select className="field" aria-label="Active project" title={selected?.name} value={selected?.id ?? ''}
        disabled={!projects || saving || disabled}
        onChange={(event) => onSelect(projects?.find(({ id }) => id === event.target.value) ?? null)}>
        <option value="">{loadError ? 'Projects unavailable' : projects ? 'No project selected' : 'Loading projects…'}</option>
        {projects?.map((project) => <option key={project.id} value={project.id}>{project.name}</option>)}
      </select>
      <button className="button button-secondary project-create" ref={createButton} type="button" aria-label="New project"
        title="New project" aria-expanded={creating} disabled={!projects || disabled} aria-disabled={saving || undefined}
        onClick={() => {
          if (saving) return
          if (creating) closeCreateForm()
          else setCreating(true)
        }}>
        <Plus size={15} aria-hidden="true" /> <span>New project</span>
      </button>
      {loadError && (
        <div className="project-popover project-feedback" role="alert">
          {loadError}{' '}
          <button className="text-accent hover:underline" type="button" onClick={() => {
            setLoadError('')
            setAttempt((current) => current + 1)
          }}>Try again</button>
        </div>
      )}
      {creating && (
        <form className="project-popover project-form" aria-label="New project" onSubmit={submitProject}>
          <input className="field" aria-label="Project name" placeholder="Name your project" value={name}
            autoFocus required maxLength={64} disabled={saving || disabled}
            onChange={(event) => setName(event.target.value)} />
          <button className="button button-primary" disabled={saving || disabled || !name.trim()}>Create project</button>
          <button className="button button-secondary" type="button" disabled={saving} onClick={closeCreateForm}>Cancel</button>
          {createError && <p className="project-feedback" role="alert">{createError}</p>}
        </form>
      )}
    </div>
  )
}

export function ProjectEditPicker({ project, selected, onSelect }: {
  project: Project
  selected: ImageEdit | null
  onSelect: (edit: ImageEdit | null) => void
}) {
  const [edits, setEdits] = useState<ImageEdit[] | null>(null)
  const [loadError, setLoadError] = useState('')
  const [attempt, setAttempt] = useState(0)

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
  }, [attempt, project.id])

  if (!edits?.length && !loadError) return null

  return (
    <section className="inspector-section" aria-label="Saved edits">
      <label className="project-field">
        <span>Saved edits</span>
        <select className="field" value={selected?.id ?? ''} disabled={!edits?.length}
          onChange={(event) => onSelect(edits?.find(({ id }) => id === event.target.value) ?? null)}>
          <option value="">{loadError ? 'Edits unavailable' : 'Select a saved edit'}</option>
          {edits?.map((edit) => <option key={edit.id} value={edit.id}>{edit.name}</option>)}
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
    </section>
  )
}
