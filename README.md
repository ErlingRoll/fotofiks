# Fotofix 1.0.0

Fotofix is a local photo and video studio for building and exporting albums from your own media.

## Run locally

Requires Node.js 22.12+ with npm and Python 3.11+ with venv and pip. From the project folder, run this on Linux, macOS or Windows.

```sh
npm install
```

Both `npm install` and `npm ci` create or reuse `.venv` and install the Python packages in `requirements.txt`. If you disable npm install scripts, run `node scripts/setup-python.mjs` from the project folder afterward.

### Development

```powershell
npm run dev
```

Open the URL printed by Vite, usually [http://127.0.0.1:5173](http://127.0.0.1:5173). React updates as you edit the frontend. Uvicorn reloads when Python files under `backend/` change, and Vite forwards API requests to the development backend on port 8001. Production uses port 8000. The development address is configured in `scripts/dev-server.json`. Press Ctrl+C to stop both development processes.

Use React-Toastify for toast notifications. The app mounts its shared toast container in `src/main.tsx`.

### Run the production build locally

```powershell
npm run build
.\.venv\Scripts\python.exe -m uvicorn backend.app:app --host 127.0.0.1 --port 8000
```

Open [Fotofix](http://127.0.0.1:8000).

## Import and preview

- Use **Import files**, drag files into the workspace, or choose **Import folder** from the arrow beside **Import files**. Select an item in the library to preview it.
- On Windows and Linux, insert an SD card and choose it from that same import menu. Fotofix remembers the card in this browser and recognizes its volume ID when it reconnects, even if the drive letter or Linux mount point changes. Use **Import from SD card** to copy supported media from `DCIM` and supported camera video folders, including Sony's `PRIVATE/M4ROOT/CLIP`.
- On Linux, leave Fotofix open and insert your card. Fotofix checks every few seconds and asks UDisks2 to mount recognized FAT or exFAT SD cards read-only. The first time you use a generic removable USB reader, choose **Mount** beside the volume name in the SD card list. Fotofix remembers your choice by filesystem UUID and can mount that card automatically next time. Import starts only when you choose **Import from SD card**.
- The Linux computer running Fotofix needs `lsblk` for detection and `busctl` plus UDisks2 for automatic mounting. Fotofix uses your desktop permissions and leaves existing mounts alone. If mounting is unavailable or the card has multiple partitions, open it in your file manager and use the SD card list or **Import folder**. Cards without a UUID need to be selected again after remounting. Eject through your file manager when finished.
- For Sony Wi-Fi transfers, set PlayMemories Home to save to a folder such as `Pictures\Sony Inbox`. After **Send to Computer** completes on the camera, choose that folder in Fotofix.
- Fotofix stores originals, projects and library metadata in `~/.local/share/fotofiks/media` under your home directory. All checkouts share this library by default. Set `FOTOFIX_MEDIA_DIR` before starting Fotofix to use a separate library. Fotofix checks file contents to skip duplicates, including renamed files. A matching file size triggers an early check. SD card imports still read the file to verify it, but skip the temporary copy for a match. File and folder imports can also skip uploading matches up to 64 MiB in browsers with Web Crypto. Other files use the usual streaming import. Existing copies keep their folders and labels.
- If your library is still in a checkout’s `.media` directory, set `FOTOFIX_MEDIA_DIR` to its absolute path to keep using it. Fotofix does not move existing libraries automatically.
- Photo formats include JPEG, PNG, WebP, GIF, AVIF and Sony ARW. A Sony RAW and JPEG with the same base filename and matching capture metadata appear as one photo. Use **JPEG** or **RAW** above the preview to choose which version appears in the library. The choice is saved in this browser for each photo.
- RAW previews use `rawpy` to render the sensor data. Both original files stay available in local storage, and library album and tag changes apply to both. Fotofix uses the bundled FFmpeg encoder to play supported MP4, M4V, MOV, and WebM formats when the browser needs a compatible copy.

## Organize the library

- Browse the Library as a grid and select a file to preview it. Drag the divider to resize the preview on the right. Right-click empty space to create a folder, or right-click a file for actions such as **Move to folder**.
- Drag library files onto a folder or a breadcrumb to move them. Drop files from your device onto a folder to import them there, or onto the grid to import them into the open folder.
- In a folder, open the first tile marked **..** to go up one level. To delete a file or a folder, right-click its tile and confirm **Delete**. Fotofix moves the selected files or the folder and its contents to the `.trash` directory inside media storage. Copies already added to projects stay in those projects.
- Open a photo or video and enter a tag or album name below the preview. Type a new name or pick an existing one. A file can belong to several albums and have several tags.
- With a project open, check **Hide already added** in Library to see only files outside that project. This also unchecks selected photos already in the project, including paired versions.
- Choose **Archive** below the preview, or use **Select** to archive several items together. Both versions of a RAW/JPEG pair stay together. **Active** is the default view. Choose **Archived** and browse the original folder to **Restore** items. Switching views clears filters and selections. The archive count covers all folders.
- Archiving retains originals, tags, folders and project copies. It uses the same disk space. Repeat imports still skip identical files. New Navi album updates and whole-library selections skip archived files. Folder deletion is available only in **Active**. Move or restore archived files before deleting a containing folder.
- Search the open folder by filename, tag or album. **Filters** narrows results by media type, album, tag or active project. A paired photo counts as being in the project if either version has been copied. Sort by import order, filename or combined file size. **Compact grid** fits more thumbnails on screen.
- Use the arrow keys to move between tiles. Press Enter on a file or use its expand button to review it full screen. Browse with the arrows or swipe between photos, zoom in to inspect details and use **Select** to keep a pick. Escape returns to the current tile.
- In **Select** mode, click tiles or checkboxes and Shift-click to select a range. Picks survive folder and filter changes. The hidden count shows how many are outside the current results. Tags, albums and project copies apply to all picks, while dragging moves only visible checked files. **Clear all** resets your picks and **Done** exits selection mode.
- Choose **Select**, pick photos, then **Set location** in the selection panel. Click the map or enter latitude and longitude, then choose **Save location**. This includes hidden picks and both versions of paired photos. Videos are skipped. Click the coordinates or **Different locations** to change or remove a location. OpenStreetMap receives requests for the map areas you view. Coordinates are stored in the local library database only and are not embedded in originals or exports.
- Fotofix saves album membership and tags in `organization.sqlite3` alongside the imported originals. Albums appear in the filter while they contain files.

## Build a project album

- In **Project media**, choose **New folder**. Open a folder and choose **New subfolder** to nest another one. Choose **All media** to create another top-level folder. Counts show the copies directly in each folder. You can delete an empty folder with its trash button.
- **Add** copies new media into the open folder. Drag a copy onto a folder or use **Move to folder**. **Unfiled** holds copies outside folders. Each source has one copy per project. Moving it keeps its edits, cover status and album position.
- **All media** shows the complete export order. In a folder, reordering swaps only that folder’s positions in the album. Preview and export always include the entire project.

- Open a project and choose **Add** (+) next to **Project media**. Check the photos and videos you want or choose **Select all visible**, then use the add button below the list to copy the selection. To copy a single file from **Library**, open it and choose **Add copy to project**. When a photo has both JPEG and Sony RAW versions, choose the source version before copying.
- Select a photo in **Project media** before adding copies. New copies go immediately after that photo in album order. A batch stays together in Library sort order or, for **Select with Navi**, in proposal order. Existing copies keep their order. If no project row is selected, new copies go at the end. **Update album with Navi** still places new photos by capture time.
- Open a copy in **Project** and choose **Edit photo** or **Edit video**. Try a look such as **Polish**, **Golden hour**, or **Soft film**, then fine-tune brightness, contrast, saturation, and warmth. Photos also support crop, rotate, and flip. Video adjustments show a still-frame look preview in the editor and apply to the full clip on export. Animated images use their first frame.
- Use **Text** to add a title and caption with Classic, Playful, or Artsy styling. **Undo** and **Redo** keep up to 100 changes while the editor is open. Use Ctrl+Z and Ctrl+Shift+Z (Command on Mac) or Ctrl+Y. Text fields keep their own editing shortcuts. For photos, **Before** shows the last saved version and **After** returns to the current draft.
- Save changes, then drag numbered rows in **Project media** to arrange the album. For a long move, type a position in the number field beside the arrows, then press Enter or choose **Move**. Escape cancels the entry. The up and down arrows move one place at a time. Project copies and edits live under `.projects` in the media storage directory. **Saved edits** gives access to image copies made with earlier versions.
- Use **On photo** in the photo editor to place a short caption, a sticker, or both inside the photo. Drag the caption or move it with the arrow keys, or choose a preset position. The overlay appears in the live preview and renders into exported photos.
- Choose **Download edited photo** to save a single full-size JPEG or a PNG with its transparency. Choose **Use as album cover** to give the album a large opening photo. The cover appears in the live preview and in both ZIP formats.
- Choose **Edit album** in the project or inside **Preview album**. Type in the outlined fields to change the album title, introduction, existing chapter headings and descriptions, or individual titles and captions. The album title is separate from the project name. Keep a title and each chapter heading, and clear optional text to remove it.
- In **Edit album**, uncheck **Show photo count** under the title to hide the number on the cover. This setting applies to that album’s preview and future ZIPs. Turn it back on in the same place.
- Changes save locally as you type. **Undo** reverses the last field edit and works until you close the preview. **Done** waits for saves and shows the finished layout. If a save fails, keep the preview open and retry. No Navi request or album regeneration is needed. Export a fresh ZIP to update an offline copy.
- Choose **Preview album** to view the layout and captions. In the preview you can prepare a smaller preview ZIP or a full-quality ZIP. **Export album** starts the full-quality ZIP directly. Extract either ZIP and open `index.html` to use the album offline with its rendered photos and playable videos.
- Click any album photo to open it full screen. Use the chevrons, arrow keys, or a swipe to browse the photos. Use **Close** or Escape to return to the gallery. The viewer works in the live preview and offline album.

### Create with Navi

Connect to Tailscale with the account that owns Navi. Set `FOTOFIX_NAVI_URL` to the HTTPS address you use to open Navi, such as `https://navi.example.ts.net`, before starting Fotofix. You can also put that address alone in `~/.config/fotofiks/navi-url`. The environment variable takes priority.

Fotofiks uses a separate **Fotofiks · project name** chat per project in Navi. It uses the project ID even if two titles match. Selection, planning, editing and proofing use that conversation. A book started from Library opens its own album conversation. Projects share Navi’s memory and your style preferences. Fotofiks can only create a project chat, send a project message or look up a reply in that chat. It cannot read or post to Main. Earlier messages in Main stay there. If the server lacks project chat support or the chat is archived, Fotofiks stops. Update Navi or restore the chat to continue.

- Open a project with media and choose **Plan with Navi**. For example, ask “Open with a quiet photo, build up to the concert, and use a warm film look throughout.” Navi can sequence all project copies across folders, choose a photo cover, and suggest titles, captions, styles and visual edits. Review the order and changes, then choose **Apply to project** to save them together. **Undo plan** is available until you close the confirmation. Folder assignments and originals stay intact.
- In **Edit photo** or **Edit video**, choose **Navi**. Ask for a look or caption, or turn a photo into a postcard with a greeting and a sticker. **Apply to draft** adds one undoable edit. Adjust it before choosing **Save changes**.
- **Attach a brief** in the editor or project planner to include one UTF-8 file (TXT, Markdown, CSV, TSV, JSON, JSONL or YAML). The filename and contents become part of the saved request and any follow-up visual review. Keep it short and leave out sensitive information.
- **Ask Navi** sends your request and editing context to the project chat. This includes filenames, current text and settings, plus album order and cover for project plans. Larger albums use shortened context to fit Navi’s 16,000-character message limit. If the list still cannot fit, use a smaller project.
- **Previews are on by default.** Fotofix includes a reduced photo, a video still or a numbered sheet of up to 100 project items. It strips metadata and keeps originals local. Uncheck the preview box for a text-only request. Projects above 100 items use text only. Closing the dialog stops waiting, but a submitted request may still finish in saved chat.

#### Recover interrupted work

Fotofiks retries temporary connection failures up to three times. After a lost response it checks the message ID in the same chat before resending. If the server cannot confirm what happened, check the project conversation before starting over.

**Resume selection** and **Resume album** use the original scope. Fotofiks rebuilds previews locally and reuses matching replies. A changed photo, prompt or preference may need a new review. Return to the original project or Library after a restart. A project change may require a fresh start. Checkpoints live beside the project data in `.navi-selection.sqlite3` and `.navi-album.sqlite3`. They include the brief, input IDs or project records, message IDs and replies. They contain no image data. Each new run replaces that workflow’s checkpoint for the source. Applying or dismissing a selection clears it.

#### Select and remove photos with Navi

Open **Project** and choose **Select with Navi** beside **Choose media** in an empty project or under **Project media** once it has copies.

- **Add photos** searches the entire Library, the current filtered Library view, or the items checked in Library (including hidden selections). Check the scope and photo count before starting. Navi skips videos and captures already in this project. She can compare both versions of a RAW/JPEG pair and pick one. Selection has no photo limit by default. Enter a maximum only if you want to limit the number of picks.
- For both **Add photos** and **Update album with Navi**, Fotofiks compares new captures locally with the original compositions across the project, including the cover and other folders. It skips very close repeats before selection. For possible matches it shows Navi the closest edited project preview alongside the candidate. Only new photos can be proposed. If you want a specific alternate take, you can still add it manually from Library. Start a fresh selection to use these checks on older proposals.
- **Remove photos** considers saved photos across all project folders. Try “Remove weaker takes of the same scene, but keep unique moments even if they’re a little soft.” Navi must identify each proposed removal explicitly. The album cover and videos are protected.
- **Ask Navi to select** sends numbered photo previews in batches, visual measurements, the brief and style preferences to Navi’s saved chat. Your originals stay local. Navi reviews her choices again and explains each pick. Large selections can take many turns. You can close the dialog and return to **Review selection** in this project while the API keeps running. Cancellation stops further requests. Messages already sent can remain in chat.
- Inspect the previews, uncheck any exceptions and choose **Add** or **Remove** with the displayed count. Additions go to the project folder shown at review. **Start over** discards the proposal. If your project changes during selection, reload and ask again.
- **Restore last removal** in the selection dialog brings back the last available batch with saved edits. Removed copies stay on disk in the project and never delete Library originals. Re-added sources are skipped during restore. If a folder was deleted, its photos return to Unfiled.

#### Update an existing album with new imports

1. Import the card into **Library**. Fotofiks recognizes identical files by content. You can leave the older files on the card.
2. Open the existing project and choose **Album → Update album with Navi**. The first check starts at the creation time of the project record. Later checks also exclude batches you finished here. Matching Sony RAW and JPEG files count as one capture. Videos and photos already in the album are excluded.
3. Uncheck unrelated imports to leave them for later. Add a brief if useful, then choose **Review new photos**. The project's named Navi chat gets numbered previews, detail crops, capture times, style preferences and relevant album text and pages. Navi selects, develops and checks the additions. You can close the dialog during review and reopen it to see progress or resume an interrupted job.
4. Inspect the edited previews, captions and placements. Fotofiks uses camera times to find nearby pages without splitting existing spreads. Photos with missing times go at the end. Navi checks the edited sequence in order, with overlapping pages for long additions. In a designed book she can open chapters by day or by an identifiable place, where the next existing chapter stays intact. Headings use the camera date when no place is confirmed. Check dates and placement if the camera clock was wrong. New captions are sparse place names that pass a second visual check. Selection reasons are only shown in the review. If you have a proposal from an earlier version, choose **Review sequence** to reuse the saved edits without repeating selection.
5. Uncheck any unwanted suggestions and choose **Add … to album**. This keeps the same album, cover, text, folders, existing edits and relative order. New copies go into **Unfiled**. The whole submitted batch counts as reviewed for this album, including skipped choices. **Mark reviewed** finishes without adding photos. **Discard** leaves the batch available for another review. If you changed the album during review, discard the outdated proposal and start again.

To revisit older imports, use **Select with Navi**. **Make album with Navi** creates a separate project.

#### Make a book from an open project

Choose **Make album with Navi** beside **Plan with Navi** in the Project header. Navi considers the saved photos across all project folders, even when you are browsing one folder. She skips videos. Only versions in the project are used, so library files can be offline. Matching RAW and JPEG copies in the same folder count as one capture.

Add an optional brief, leave **Maximum photos** blank for unlimited selection or enter a positive whole number, then choose **Create reviewed album**. The starting previews reflect your saved edits. Navi receives those previews, detail crops, saved settings, titles, caption excerpts and project direction in saved chat. She selects, develops and reviews a separate album. The original project keeps its order, folders, cover and edits. Return to the source project for **Album progress** or **Album ready**, then choose **Open project** to work on the result.

For changes to the open project itself, use **Plan with Navi**. For one photo, use **Edit photo** and choose **Navi**.

#### Make a book from a shoot

1. Import the shoot into **Library**. Browse to the folder or filter the grid. Choose **Make album with Navi** to include all visible photos. For a subset, use **Select** first. Checked items stay selected across filters, including hidden selections. Videos are skipped.
2. Give Navi an optional brief and leave **Maximum photos** blank for no limit (the default). Enter a positive whole number if you want a smaller book. Unlimited lets Navi choose any number of keepers. It doesn’t force every photo into the book. Try “A quiet morning on the coast. Keep the blue light and use very few words.” Choose **Create reviewed album**. This starts a series of saved-chat requests. Previews, selected detail crops (including faces), visual measurements, your brief and style context go to Navi. Original files and filenames stay local. Choose **Album language** (Norwegian Bokmål by default). Turn on **Use photo locations for captions** to share the local camera day and approximate latitude and longitude rounded to one decimal place. Library pins take precedence over embedded GPS. Add known place names in the brief. No external geocoder or device location history is used.
3. **Run in background** lets you keep browsing. Return to **Album progress** or **Album ready** in Library. One job runs at a time. Leave the API running and avoid other saved-chat requests during a long shoot. Closing the tab is fine. After a backend restart, choose **Resume album** to continue. **Cancel album** stops further work. Already submitted turns can finish and remain in saved chat.
4. Read the review and browse the result. **Open project** lets you change any keeper, add omitted shots from the library, reorder or remove copies, and export. The review describes the initial version. Both ZIPs for designed photo-only projects contain the offline gallery and a landscape A4 **book.pdf**. Use full quality for print. Adding video keeps the gallery and skips the PDF.

For a new edition, open a project and choose **Refine the existing album**. It starts in project order, reconsiders the existing edits and rewrites the text. **Compare with** optionally allows photos from one other project to be considered in the same project chat. Navi compares a sample of nearby visual alternatives, assigns prominent and supporting roles, and can use asymmetric pairs, a lead photo with stacked details, panoramas and chapter openers. The existing projects are preserved for comparison.

For an initial selection or a smaller maximum, Navi compares batches of 12 captures, including both versions of recognized Sony ARW/JPEG pairs. The first comparison uses the local RAW preview. Navi can request native crops, choose one version per capture and compare finalists across batches. Large shortlists are designed and reviewed in sections with a shared title, cover and style. Each following proof includes the previous closing spread to check the transition. She designs chapters, full-width images, pairs and trios, chooses the cover, typography and palette, then develops the selected sources. New keepers and revised photographs get a full-size local render through the export encoder. Navi sees source and output previews, clipping measurements and detail crops centered near a detected face or the center. These checks can miss blinks, movement or poor focus.

If a technical review reply is invalid, Fotofiks gives Navi two chances to correct it with specific feedback and the same proof. If the group still fails, she checks each photo separately. An unresolved individual review pauses the album for **Resume album**.

A separate visual review inspects a proof sheet of the whole sequence. Corrections get rendered and reviewed again. Long books use overlapping proof sheets. The technical review allows two revision rounds and the book critic allows three. Missing approval, invalid replies or cancellation leave no visible partial project. Only approved keepers are copied into a new project. Originals and existing projects stay intact. Thousands of captures can require many saved-chat turns and temporary disk space.

For manual refinements open **Edit photo**. **Light & white balance** includes exposure in stops and separate shadow and highlight controls. **Tone curve & color** adjusts three tonal ranges and RGB channels. **Detail & lens** includes sharpening, noise reduction, radial distortion correction, straightening, zoom and crop center. **Radial mask** adjusts brightness in one feathered ellipse. Coordinates are percentages from the top left. Development uses a 16-bit linear RAW conversion with camera white balance before tone mapping. The lens control is manual and the RAW decoder supports Sony ARW.

#### Photography and self-review

Navi can recall relevant memories and recent context through her saved chat. For preferences that should always be included, use **Style & art direction**. Turning off local learning leaves saved-chat recall unchanged.

Fotofix loads [Navi’s photography skill](backend/skills/photography/SKILL.md) automatically. Try **Review my edit** to check a draft or **Tell a story** to plan the album. Navi uses preview brightness, near-black and near-white percentages, color averages and edge detail alongside her visual judgment. These readings describe the reduced image. Check fine focus at full resolution.

When previews are on and Navi proposes changes, Fotofix renders them locally and sends one more saved-chat message with numbered before-and-after pairs in the proposed order. Navi can confirm or refine the result once. Review the final proposal before applying it. If review fails, the dialog identifies the unreviewed first suggestion.

#### Refine captions with trip history

In an existing project, open **Plan with Navi → Trip captions**. Select a trip-only Google Maps Timeline JSON export or OwnTracks JSON or Recorder .rec files, or combine them in the same file picker. GPX with timed points and CSV with timestamp, latitude and longitude also work. Use UTC or ISO timestamps with explicit offsets, or Unix seconds or milliseconds. This reads exported data, with no connection to a Google or OwnTracks account.

**Match timestamps** reads original capture times (including ARW) and any camera UTC offsets. If the clock is uncertain, compare the counts for Japan, Norway and UTC for photos missing offsets. A higher count alone cannot prove the camera zone. Check a known place and time, choose the zone and match again. Correction adds signed seconds to the camera clock. A minute fast takes −60. Ambiguous daylight-saving times, missing dates and conflicting fixes stay unmatched. Fotofiks uses a visit interval or the nearest fix within two minutes, skipping reported uncertainty over 150 metres. A moving vehicle can still cover a long distance in that time.

Files are processed in memory by the local Fotofiks server. Check the proposed matches before **Suggest labels**. Only the checked photos' numbered previews, current captions, chapters, camera times and approximate areas rounded to 0.01° are sent to this project's saved Navi chat. The full track is never sent to Navi. **Use photos without location history** omits all positioning data. Select individual Norwegian labels to save in place. Use **Undo plan** before closing to revert. This workflow never creates a new album or writes location pins.

#### Teach Navi your style

- Open **Style & art direction** in either dialog. Save personal preferences for this library and a separate brief for this project. Both guide photo and album requests. The current request takes priority.
- With **Learn from my choices** enabled, saving a Navi-assisted edit records your final settings and any slider corrections. Applying an album records a summary of its look. **Undo plan** removes its entry. **Not my style** records a rejection without editing the project. Closing a suggestion or cancelling a draft teaches nothing.
- Fotofix keeps your notes and the last 12 choice summaries in `.projects/navi.sqlite3` inside your local media directory. These summaries omit filenames, image data and caption contents. Navi receives your notes, up to six recent examples and the latest album reference in that history for this project. This guides each request without training model weights.
- Turn learning off to stop recording and sharing examples. Your written notes still apply. You can edit those notes or clear local choice history independently. Clearing local history leaves prior messages in Navi’s saved chat.

### Export for Turprep

In the project Album panel, select **Export for Turprep**. Set the inclusive trip dates and destination time zone. Only set the camera clock zone if you know which clock it used. Recorded UTC offsets take precedence. Shots without a resolvable clock, including ambiguous daylight saving times and videos, need manual dates. Check departure, transit and midnight photos. The browser remembers the last submitted date settings and manual choices for this project on this device.

Choose full quality or smaller previews, then **Prepare daily ZIPs**. Download each dated ZIP and select them together in Turprep. Each day contains the edited media, captions, chapter starts, capture times when known and stable project IDs. The master album stays intact. These ZIPs omit the PDF. Turprep automatically transfers larger days in 8 MiB parts without resizing or recompressing. Each day supports 200 items and 50 MiB per media file. Normal offline exports are unchanged. A day update should include the day's complete selection so existing comments stay attached.

### Update Turprep captions without a ZIP

Save your edits in the album preview, then choose **Sync Turprep captions** in the project Album panel. Keep Fotofiks open on localhost or 127.0.0.1. In the Turprep tab, sign in as the owner, choose the existing trip, review the differences and **Save selected**. If sign-in takes you away from the review, reopen it from Fotofiks.

This sends a snapshot of saved photo and video titles, captions and project item IDs to the Turprep tab. Chapter starts use the same formatting as daily exports. Clearing text in Fotofiks can clear it in Turprep when you select that change. Items without a unique matching Fotofiks ID are skipped. The sync leaves files, dates, order, comments and publication settings alone. It does not update album headings or introductions. Run it again after further edits.

### Original layout in Turprep

After saving album edits, choose **Save Turprep layout**. In Turprep open the trip settings,
choose **Fotobok → Velg oppsett** and select `fotofiks-layout.json`. The layout uses the saved
cover, book text, theme, order and spreads. It contains project item IDs and no photo files.
Use the private preview before saving for followers. Use **Sync Turprep captions** separately
for changed photo titles or captions. Export a fresh layout after changing chapters or page design.
