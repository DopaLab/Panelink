<div align="center">
  <img src="panelink/assets/logo.png" alt="" width="96">
  <h1>Panelink</h1>
  <p><strong>From raw comic pages to a lettered chapter.</strong></p>
  <p>A local Windows studio for translating and lettering manga, manhwa, manhua, and webtoons with the AI you choose. <strong>Version 1.8.0</strong></p>
  <p>
    <a href="https://github.com/DopaLab/Panelink/releases/latest"><img alt="Download for Windows" src="https://img.shields.io/badge/Download_for_Windows-6534A9?style=for-the-badge"></a>
    <a href="https://ko-fi.com/fgtranime"><img alt="Support on Ko-fi" src="https://img.shields.io/badge/Support_on_Ko--fi-F05D4F?style=for-the-badge&amp;logo=ko-fi&amp;logoColor=white"></a>
  </p>
  <p><a href="#quick-start">Quick start</a> · <a href="#cleanup-and-lettering">Screenshots</a> · <a href="#chapter-export-userscripts">Chapter exporters</a> · <a href="#what-to-expect">What to expect</a> · <a href="docs/BUILD.md">Build the 1.7.1 source edition</a></p>
</div>

[![Panelink 1.8.0 lettering editor with page thumbnails and independent text and cleanup tools](docs/screenshots/v1.8.0/Lettering.png)](docs/screenshots/v1.8.0/Lettering.png)

Panelink keeps the artwork, lettering, glossary, and edit history on your PC. You send a compact batch to a vision-capable AI and bring back a structured reply. Then you can review a single balloon, repair its cleanup, or reletter the whole page without losing the rest of your work.

| Prepare | Translate | Finish |
| --- | --- | --- |
| Import a PDF or ordered page images. Export a batch with clean references and a placement grid. | Use your preferred AI to return translation and placement JSON. Keep recurring names consistent with the series glossary. | Review cleanup and lettering separately, fix flagged regions, and export an ordered chapter. |

## New in 1.8.0

- A streamlined chapter and page workspace, with better lettering and cleanup controls, independent resizing, protected regions, and easier keyboard editing.
- More robust AI response validation, focused repairs, and a shorter handoff prompt.
- Background previews, bounded caches, and safer autosave/recovery.

On the test PC, seven page changes took **41% less time**, ten text moves **49% less time**, and memory at the first settled page was **22% lower** than in 1.7.1. Importing four PNG pages was slower in the benchmark. These are measurements from a controlled local test, not universal speed guarantees.

[Full 1.8.0 release notes](https://github.com/DopaLab/Panelink/releases/tag/v1.8.0)

## Quick start

1. **Install.** Download the Windows x64 installer from [Releases](https://github.com/DopaLab/Panelink/releases/latest). The installer runs without a separate Python installation. Windows may identify it as unsigned. Close Panelink and back up its library before updating.
2. **Create a chapter.** Choose **New chapter**, enter the series and chapter names, and add a PDF or page images. Sort images by filename or drag them into reading order. Set the source and target language and the reading direction.
3. **Send a batch.** Choose **Export AI ZIP** and save the AI ZIP. Open **Last handoff** to copy the prompt or the ZIP file. Attach the ZIP to your AI and paste the prompt.
4. **Import the response.** Copy the AI's JSON and open **Import AI response**. Review the populated text and validate it. If one page fails validation, you can import the valid pages and correct the rest separately. A finished-bubble-sheet response also needs its matching PNG.
5. **Review the artwork.** Select a region on the page. Switch between **Text** and **Cleanup** to drag each independently. Resize lettering with corner handles, nudge it with the arrow keys, or double-click to edit it. When erasing would hurt the art, use **Place small caption** to keep the original and place the translation beside it.
6. **Export the chapter.** Choose **Export chapter → Translated PDF** or **Translated ZIP**. The ZIP contains only ordered JPEGs with zero-padded names such as 0001.jpg and 0010.jpg. **Comic archive** also lets you pick ZIP, CBZ, CBR, RAR, or 7z and JPEG, PNG, WebP, AVIF, or HEIC pages.

### Fix a region without redoing the chapter

Open **Page tools → Chapter error summary**. Jump to the flagged region, copy the report with its fix-only prompt, or make a **repair ZIP** containing only the affected crops. Bring the returned fixes back with **Import targeted repair**. Panelink checks whether each target has changed since the repair ZIP was created.

For hands-on work, the cleanup brush can paint with sampled color, inpaint, or blur. You can trim a stroke, feather its edge, and undo or redo changes even after reopening the chapter. **Chapter transcript** provides on-demand search and exact replacement. The glossary spelling check runs offline.

### Retouch or letter a page with an image editor

Under **Page tools**, copy or save a page for cleanup, or use **Copy page with lettering brief** to include the exact saved wording and placement. You can paste the brief separately if your image editor accepts one clipboard format at a time. Return the image with **Paste returned page** or **Open returned image**. Clean artwork sits beneath Panelink's lettering, while a finished lettered image becomes the translated page. Keep the original framing and the page ticket in the filename if your image editor strips metadata.

## Cleanup and lettering

Switch views to inspect the cleanup and lettering. The captures below are from the actual 1.8.0 editor using original test artwork.

| Cleaned artwork | Translated lettering |
| --- | --- |
| [![Cleaned comic page with empty dialogue balloons and the original sound effect preserved](docs/screenshots/v1.8.0/Cleanup.png)](docs/screenshots/v1.8.0/Cleanup.png) | [![The same page with dialogue restored in English and the sound-effect caption selected](docs/screenshots/v1.8.0/Lettering.png)](docs/screenshots/v1.8.0/Lettering.png) |

### Original and translated page

| Original | Translated |
| --- | --- |
| [![Original Chinese test page](docs/screenshots/v1.8.0/Crossing-original.png)](docs/screenshots/v1.8.0/Crossing-original.png) | [![Translated test page after correction and lettering](docs/screenshots/v1.8.0/Crossing-translated.png)](docs/screenshots/v1.8.0/Crossing-translated.png) |

## Chapter export userscripts

These optional browser scripts export images already available to your reader as a PDF or ZIP. They run separately from Panelink.

| Reader | Install |
| --- | --- |
| Kuaikan | [Kuaikan Chapter Exporter](https://github.com/DopaLab/Panelink/releases/latest/download/kuaikan-chapter-exporter.user.js) |
| Toonkor | [Toonkor Chapter Downloader](https://github.com/DopaLab/Panelink/releases/latest/download/toonkor-chapter-downloader.user.js) |

Install a compatible userscript manager, open the script download, and review and confirm its permissions. Open a supported chapter and use the script's export controls. Import the resulting PDF directly into Panelink. For a ZIP, extract the images first and add them as chapter pages. Use the tools with material you are authorized to download and translate. [Userscript setup, permissions and contribution guide](userscripts/README.md)

## What to expect

- **You supply the AI.** Panelink generates prompts and packaging, applies structured edits, and exports the result. The desktop app requires no AI account or API key. Files are shared with an external provider when you attach them yourself.
- **Review is part of the workflow.** Balloon detection and AI placement can miss lettering or choose a poor mask. Use the original, cleaned, and translated views to check before publishing. Inpainting works best on small areas.
- **Progress stays local.** Chapters, page images, and glossaries live under the Panelink folder in your Windows local app data. Panelink reopens the last chapter and page. Back up the library folder while Panelink is closed if you want to preserve your projects.
- **Lettering fonts.** The Windows installer includes Comic Neue. You can select an installed font in **Font…**, including Ames if you have installed it separately.

### Source and release

The latest downloadable Windows binary is 1.8.0. The source currently published in this repository is the 1.7.1 edition; its build instructions apply to that edition.

## Support Panelink

If Panelink helps with your chapter, a GitHub star helps other readers and letterers find it. You can also [support development on Ko-fi](https://ko-fi.com/fgtranime).

When reporting an issue, include your Panelink version, the expected behavior, and a short example or the copyable chapter error report. Share only pages you have permission to share.
