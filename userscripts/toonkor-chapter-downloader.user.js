// ==UserScript==
// @name         Toonkor Chapter Downloader
// @namespace    ToonkorDownloader
// @version      1.1
// @description  Download chapter images in order as ZIP or PDF
// @match        *://*.toonkor.net/*
// @run-at       document-idle
// @grant        GM_xmlhttpRequest
// @connect      *
// @require      https://cdn.jsdelivr.net/npm/jszip@3.10.1/dist/jszip.min.js
// @require      https://cdn.jsdelivr.net/npm/jspdf@2.5.2/dist/jspdf.umd.min.js
// ==/UserScript==

(function () {
    'use strict';

    if (!location.pathname.endsWith('.html')) return;

    function getImages() {
        return [...new Set(
            [...document.querySelectorAll('img')]
                .map(img =>
                    img.getAttribute('data-src') ||
                    img.getAttribute('data-original') ||
                    img.currentSrc ||
                    img.src
                )
                .filter(src =>
                    src && /\d{12,}_\d{4}\.(jpeg|jpg|png|webp)(?:[?#].*)?$/i.test(src)
                )
                .map(src => new URL(src, location.href).href)
        )];
    }

    function getTitle() {
        return document.title
            .replace(/\s*-\s*Toonkor.*$/i, '')
            .replace(/[<>:"/\\|?*]/g, '_')
            .trim();
    }

    function downloadImage(url) {
        return new Promise((resolve, reject) => {
            GM_xmlhttpRequest({
                method: 'GET',
                url: url,
                responseType: 'blob',
                timeout: 30000,
                onload: res => {
                    if (res.status >= 200 && res.status < 300 &&
                        res.response?.size) {
                        resolve(res.response);
                    } else {
                        reject(new Error('HTTP ' + res.status));
                    }
                },
                onerror: reject,
                ontimeout: reject
            });
        });
    }

    async function fetchImage(url) {
        for (let attempt = 0; attempt < 3; attempt++) {
            try {
                return await downloadImage(url);
            } catch (e) {
                if (attempt === 2) throw e;
                await new Promise(r => setTimeout(r, 1000));
            }
        }
    }

    function saveFile(blob, name) {
        const url = URL.createObjectURL(blob);
        const a = document.createElement('a');
        a.href = url;
        a.download = name;
        a.click();
        setTimeout(() => URL.revokeObjectURL(url), 60000);
    }

    function readImage(blob) {
        return new Promise((resolve, reject) => {
            const reader = new FileReader();

            reader.onload = () => {
                const img = new Image();

                img.onload = () => resolve({
                    data: reader.result,
                    width: img.naturalWidth,
                    height: img.naturalHeight
                });

                img.onerror = reject;
                img.src = reader.result;
            };

            reader.onerror = reject;
            reader.readAsDataURL(blob);
        });
    }

    // Download interface

    const panel = document.createElement('div');

    panel.style.cssText = `
        position: fixed;
        bottom: 25px;
        right: 25px;
        z-index: 2147483647;
        background: #18181b;
        color: white;
        padding: 16px;
        border: 1px solid #444;
        border-radius: 12px;
        font: 13px system-ui, sans-serif;
        width: 250px;
        box-shadow: 0 8px 30px #0006;
    `;

    panel.innerHTML = `
        <div style="font-size:15px;font-weight:bold;margin-bottom:8px">
            Chapter Downloader
        </div>

        <div id="tk-count" style="color:#aaa;margin-bottom:12px">
            Detecting images...
        </div>

        <div style="display:flex;gap:8px">
            <button id="tk-zip">Download ZIP</button>
            <button id="tk-pdf">Download PDF</button>
        </div>

        <progress id="tk-progress" value="0" max="100"
            style="width:100%;margin-top:12px">
        </progress>

        <div id="tk-status" style="margin-top:8px;color:#bbb">
            Ready
        </div>
    `;

    document.body.appendChild(panel);

    const buttons = panel.querySelectorAll('button');

    buttons.forEach(button => {
        button.style.cssText = `
            flex: 1;
            border: none;
            border-radius: 6px;
            padding: 10px 6px;
            background: #4263eb;
            color: white;
            cursor: pointer;
            font-size: 12px;
            font-weight: 600;
        `;
    });

    const status = panel.querySelector('#tk-status');
    const progress = panel.querySelector('#tk-progress');
    const count = panel.querySelector('#tk-count');

    function updateCount() {
        count.textContent = getImages().length + ' chapter images found';
    }

    updateCount();
    setTimeout(updateCount, 2000);
    setTimeout(updateCount, 5000);

    async function run(type) {
        const images = getImages();

        if (!images.length) {
            status.textContent = 'No chapter images detected.';
            return;
        }

        buttons.forEach(b => b.disabled = true);
        progress.value = 0;

        const zip = type === 'zip' ? new JSZip() : null;

        let pdf = null;
        let completed = 0;
        const failed = [];

        try {
            for (let i = 0; i < images.length; i++) {

                status.textContent =
                    `Downloading ${i + 1} / ${images.length}`;

                try {
                    const blob = await fetchImage(images[i]);

                    if (type === 'zip') {

                        const number = String(i + 1).padStart(3, '0');

                        const ext = new URL(images[i]).pathname
                            .split('.').pop();

                        zip.file(`${number}.${ext}`, blob);

                    } else {

                        const image = await readImage(blob);

                        const scale = Math.min(
                            1,
                            14000 / Math.max(image.width, image.height)
                        );

                        const w = image.width * scale;
                        const h = image.height * scale;

                        const orientation =
                            w > h ? 'landscape' : 'portrait';

                        if (!pdf) {
                            pdf = new jspdf.jsPDF({
                                orientation,
                                unit: 'pt',
                                format: [w, h],
                                compress: true
                            });
                        } else {
                            pdf.addPage([w, h], orientation);
                        }

                        const format = blob.type.includes('png')
                            ? 'PNG'
                            : blob.type.includes('webp')
                                ? 'WEBP'
                                : 'JPEG';

                        pdf.addImage(
                            image.data,
                            format,
                            0, 0, w, h
                        );
                    }

                    completed++;

                } catch (error) {
                    failed.push(i + 1);
                    console.error('Failed image:', i + 1, error);
                }

                progress.value = ((i + 1) / images.length) * 90;
            }

            if (!completed) {
                throw new Error('All downloads failed.');
            }

            status.textContent = 'Creating ' + type.toUpperCase() + '...';

            if (type === 'zip') {

                const blob = await zip.generateAsync({
                    type: 'blob',
                    compression: 'STORE'
                });

                saveFile(blob, getTitle() + '.zip');

            } else {

                pdf.save(getTitle() + '.pdf');

            }

            progress.value = 100;

            status.textContent =
                `Saved ${completed}/${images.length} images.` +
                (failed.length
                    ? ' Failed: ' + failed.join(', ')
                    : ' Complete!');

        } catch (error) {

            status.textContent = 'Error: ' + error.message;

        } finally {

            buttons.forEach(b => b.disabled = false);

        }
    }

    panel.querySelector('#tk-zip').onclick = () => run('zip');
    panel.querySelector('#tk-pdf').onclick = () => run('pdf');

})();
