# Chapter export userscripts

The scripts collect chapter images available to the supported reader and let you save them as a PDF or ZIP for use in Panelink.

| Script | Supported page | Release download |
| --- | --- | --- |
| Kuaikan Chapter Exporter | Kuaikan comic reader paths matching /webs/comic-next/ | [Install script](https://github.com/DopaLab/Panelink/releases/latest/download/kuaikan-chapter-exporter.user.js) |
| Toonkor Chapter Downloader | Toonkor chapter pages ending in .html | [Install script](https://github.com/DopaLab/Panelink/releases/latest/download/toonkor-chapter-downloader.user.js) |

## Use a script

1. Install a userscript manager that supports GM_xmlhttpRequest, such as Tampermonkey or Violentmonkey.
2. Open the .user.js release asset. If your browser saves it as a download, open the manager's import screen or create a script and paste the file contents. Review the permissions and confirm the install.
3. Open a chapter on the supported reader. For lazy-loaded pages, wait for the reader to load its images before exporting.
4. Import the PDF into Panelink, or extract the ZIP and add its ordered image files to a chapter.

The scripts run on their declared reader URLs. They use GM_xmlhttpRequest to fetch images from the reader's image hosts and request broad host access because those hosts can vary. Their pinned JSZip and jsPDF dependencies load through jsDelivr. Both scripts use browser-side file generation. Reader layout changes, login requirements and unavailable images can affect results.

## Maintain or add an exporter

Keep one .user.js file per site in this folder with its own version and narrow page matches. Follow the site's available chapter markup and explicitly verify page order, lazy-loaded images, failure messages, ZIP contents and PDF rendering using material you may download. Run node --check on the script before sharing it. Keep site-specific changes here so the Windows app builds independently.
