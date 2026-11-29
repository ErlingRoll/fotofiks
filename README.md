# Fotofix

A local React, TypeScript, and Tailwind workspace with a Python backend for importing and previewing photos and videos.

## Run locally

Requires Node.js 22.12+ and Python 3.11+. Run this setup once from the project folder in PowerShell:

```powershell
npm ci
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
```

### Development

```powershell
npm run dev
```

Open the URL printed by Vite, usually [http://127.0.0.1:5173](http://127.0.0.1:5173). React updates as you edit the frontend. Uvicorn reloads when Python files under `backend/` change, and Vite forwards API requests to it on port 8000. Press Ctrl+C to stop both.

Use React-Toastify for toast notifications. The app mounts its shared toast container in `src/main.tsx`.

### Run the production build locally

```powershell
npm run build
.\.venv\Scripts\python.exe -m uvicorn backend.app:app --host 127.0.0.1 --port 8000
```

Open [Fotofix](http://127.0.0.1:8000).

## Import and preview

- Use **Import files**, drag files into the workspace, or choose **Import folder** to add the supported files in a folder and its subfolders. Select an item in the library to preview it.
- On Windows, insert an SD card and choose it in **Library → SD card**. The choice is stored in this browser's local storage. The app recognizes the saved card when it reconnects, even if its drive letter changes, and shows a connection toast. Use **Import from SD card** to copy supported media from `DCIM` and supported camera video folders, including Sony's `PRIVATE/M4ROOT/CLIP`.
- For Sony Wi-Fi transfers, set PlayMemories Home to save to a folder such as `Pictures\Sony Inbox`. After **Send to Computer** completes on the camera, choose that folder in Fotofix.
- Fotofix stores a copy of each original in `.media` and skips files whose contents are already present. Set `FOTOFIX_MEDIA_DIR` before starting Python to use a different storage location.
- Photo formats include JPEG, PNG, WebP, GIF, AVIF and Sony ARW. A Sony RAW and JPEG with the same base filename and matching capture metadata appear as one photo. Use **JPEG** or **RAW** above the preview to choose which version appears in the library. The choice is saved in this browser for each photo.
- RAW previews use `rawpy` to render the sensor data. Both original files stay available in local storage, and album and tag changes apply to both. MP4, M4V, MOV and WebM video playback depends on browser codec support.

## Organize the library

- Open a photo or video and enter a tag or album name below the preview. Type a new name or pick an existing one. A file can belong to several albums and have several tags.
- Use **Select** to add or remove tags and albums across multiple files. Search by filename and use the album and tag filters to narrow the library.
- Fotofix saves album membership and tags in `organization.sqlite3` alongside the imported originals. Albums appear in the filter while they contain files.

## Edit images in a project

- Choose **New project**, enter a name, and create it. Use the **Project** picker to switch projects or clear the selection.
- Select a photo in the library and choose **Edit image**. For a paired JPEG and RAW photo, choose the source version first. The editor supports rotation, horizontal flip, centered crop presets, brightness, contrast, and saturation.
- Choose **Save copy** to create a separate PNG in the selected project. Each save creates a new copy and leaves the original files intact. RAW copies use a full-resolution RAW render, and animated images are edited as a still of the first frame.
- Use **Saved edits** to reopen a copy. Choose **Download copy** to save it elsewhere or **View original** to return to its source. Project records and copies live under `.projects` inside the media storage directory.
