// ==UserScript==
// @name         Kuaikan Chapter Exporter
// @namespace    DopaLabs.WebtoonExporter
// @version      1.0
// @description  Download Kuaikan chapter images in order as ZIP or PDF
// @match        https://www.kuaikanmanhua.com/webs/comic-next/*
// @match        https://kuaikanmanhua.com/webs/comic-next/*
// @run-at       document-idle
// @grant        GM_xmlhttpRequest
// @connect      *
// @require      https://cdn.jsdelivr.net/npm/jszip@3.10.1/dist/jszip.min.js
// @require      https://cdn.jsdelivr.net/npm/jspdf@2.5.2/dist/jspdf.umd.min.js
// ==/UserScript==

(() => {
    'use strict';

    const ID = 'kk-exporter-dopalabs';
    if (document.getElementById(ID)) return;

    const sleep = ms => new Promise(r => setTimeout(r, ms));

    const selectors = [
        'img[alt="跑步"]',
        'img[alt="Running"]',
        'img[src*="-t.w1280.jpg.h"]'
    ].join(',');

    let busy = false;
    const seen = new Map();

    function chapterName() {
        const title = document.title.split('|')[0].trim();
        const id = location.pathname.split('/').filter(Boolean).pop();

        return `${title || 'Kuaikan'} - ${id}`
            .replace(/[\\/:*?"<>|]/g, '_');
    }

    function imageURL(img) {
        const attributes = [
            'data-src',
            'data-original',
            'data-lazy-src',
            'data-url',
            'src'
        ];

        const candidates = attributes
            .map(key => img.getAttribute(key))
            .concat(img.currentSrc);

        const value = candidates.find(src =>
            src && /\.(jpg|jpeg|png|webp)/i.test(src)
        );

        if (!value) return null;

        try {
            return new URL(value, location.href).href;
        } catch {
            return null;
        }
    }

    function collectImages() {
        document.querySelectorAll(selectors).forEach(img => {
            const url = imageURL(img);
            if (!url) return;

            const key = new URL(url).pathname
                .replace(/-t\.w\d+\.jpg\.h.*$/i, '');

            if (!seen.has(key)) {
                seen.set(key, { img, url });
            }
        });

        return [...seen.values()]
            .filter(item => item.img.isConnected)
            .sort((a, b) => {
                const position =
                    a.img.compareDocumentPosition(b.img);

                return position & Node.DOCUMENT_POSITION_FOLLOWING
                    ? -1 : 1;
            })
            .map(item => item.url);
    }

    function requestImage(url) {
        return new Promise((resolve, reject) => {
            GM_xmlhttpRequest({
                method: 'GET',
                url,
                responseType: 'blob',
                timeout: 45000,
                onload: response => {
                    const blob = response.response;

                    if (
                        response.status >= 200 &&
                        response.status < 300 &&
                        blob?.size > 0 &&
                        (!blob.type || blob.type.startsWith('image/'))
                    ) {
                        resolve(blob);
                    } else {
                        reject(new Error(
                            `HTTP ${response.status} or invalid image`
                        ));
                    }
                },
                onerror: () => reject(new Error('Network error')),
                ontimeout: () => reject(new Error('Timeout'))
            });
        });
    }

    async function fetchWithRetry(url) {
        let error;

        for (let i = 0; i < 3; i++) {
            try {
                return await requestImage(url);
            } catch (err) {
                error = err;
                await sleep(600 * (i + 1));
            }
        }

        throw error;
    }

    function save(blob, filename) {
        const url = URL.createObjectURL(blob);
        const link = document.createElement('a');

        link.href = url;
        link.download = filename;

        document.body.appendChild(link);
        link.click();
        link.remove();

        setTimeout(() => URL.revokeObjectURL(url), 60000);
    }

    // Floating download panel

    const panel = document.createElement('div');
    panel.id = ID;

    panel.style.cssText = `
        position:fixed;
        right:20px;
        bottom:20px;
        z-index:2147483647;
        width:255px;
        padding:16px;
        box-sizing:border-box;
        background:#191b20;
        color:white;
        font:13px system-ui,sans-serif;
        border:1px solid #444;
        border-radius:13px;
        box-shadow:0 10px 35px #0008;
    `;

    panel.innerHTML = `
        <div style="display:flex;justify-content:space-between">
            <strong style="font-size:15px">Kuaikan Exporter</strong>
            <button id="kk-close">×</button>
        </div>

        <div id="kk-count"
             style="color:#aaa;margin:12px 0">
            Scanning images...
        </div>

        <button id="kk-load">Load entire chapter</button>

        <div style="display:flex;gap:8px;margin-top:8px">
            <button id="kk-zip">Download ZIP</button>
            <button id="kk-pdf">Download PDF</button>
        </div>

        <progress id="kk-progress" value="0" max="100"
                  style="width:100%;margin-top:12px">
        </progress>

        <div id="kk-status"
             style="color:#aaa;font-size:12px;margin-top:8px">
            Ready
        </div>
    `;

    document.body.appendChild(panel);

    const $ = selector => panel.querySelector(selector);
    const status = $('#kk-status');
    const progress = $('#kk-progress');

    const buttons = [
        $('#kk-load'),
        $('#kk-zip'),
        $('#kk-pdf')
    ];

    buttons.forEach(button => {
        button.style.cssText = `
            flex:1;
            background:#ffb52d;
            color:#171717;
            border:0;
            padding:10px 7px;
            border-radius:7px;
            cursor:pointer;
            font-size:12px;
            font-weight:700;
        `;
    });

    $('#kk-close').onclick = () => panel.remove();

    function refreshCount() {
        $('#kk-count').textContent =
            `${collectImages().length} unique images found`;
    }

    refreshCount();
    setTimeout(refreshCount, 2000);

    async function loadChapter() {
        const originalScroll = window.scrollY;
        let stable = 0;
        let previousCount = -1;

        status.textContent = 'Loading all chapter images...';

        for (let i = 0; i < 250; i++) {
            window.scrollBy(
                0,
                Math.max(650, window.innerHeight * 0.85)
            );

            await sleep(350);

            const count = collectImages().length;
            refreshCount();

            const bottom =
                window.scrollY + window.innerHeight >=
                document.documentElement.scrollHeight - 10;

            if (bottom && count === previousCount) {
                stable++;
            } else {
                stable = 0;
            }

            previousCount = count;

            if (stable >= 5) break;
        }

        window.scrollTo(0, originalScroll);
        refreshCount();

        status.textContent = 'Chapter scan finished.';
    }

    async function imageForPDF(blob) {
        const url = URL.createObjectURL(blob);

        try {
            const img = new Image();

            await new Promise((resolve, reject) => {
                img.onload = resolve;
                img.onerror = reject;
                img.src = url;
            });

            const scale = Math.min(
                1,
                14000 / Math.max(
                    img.naturalWidth,
                    img.naturalHeight
                )
            );

            const width = Math.round(img.naturalWidth * scale);
            const height = Math.round(img.naturalHeight * scale);

            const canvas = document.createElement('canvas');
            canvas.width = width;
            canvas.height = height;

            const ctx = canvas.getContext('2d');
            ctx.fillStyle = '#fff';
            ctx.fillRect(0, 0, width, height);
            ctx.drawImage(img, 0, 0, width, height);

            return {
                width,
                height,
                data: canvas.toDataURL('image/jpeg', 0.94)
            };
        } finally {
            URL.revokeObjectURL(url);
        }
    }

    async function exportChapter(format) {
        if (busy) return;

        busy = true;
        buttons.forEach(b => b.disabled = true);
        progress.value = 0;

        try {
            await loadChapter();

            const images = collectImages();

            if (!images.length) {
                throw new Error('No chapter images detected.');
            }

            const zip = format === 'zip' ? new JSZip() : null;
            let pdf = null;
            let completed = 0;

            const failures = [];

            for (let i = 0; i < images.length; i++) {
                status.textContent =
                    `Downloading ${i + 1}/${images.length}`;

                try {
                    const blob = await fetchWithRetry(images[i]);

                    if (format === 'zip') {
                        const number = String(i + 1)
                            .padStart(3, '0');

                        const type = blob.type.includes('png')
                            ? 'png'
                            : blob.type.includes('webp')
                                ? 'webp'
                                : 'jpg';

                        zip.file(`${number}.${type}`, blob);
                    } else {
                        const image = await imageForPDF(blob);

                        const orientation =
                            image.width > image.height
                                ? 'landscape'
                                : 'portrait';

                        if (!pdf) {
                            pdf = new jspdf.jsPDF({
                                orientation,
                                unit: 'pt',
                                format: [
                                    image.width,
                                    image.height
                                ],
                                compress: true
                            });
                        } else {
                            pdf.addPage(
                                [image.width, image.height],
                                orientation
                            );
                        }

                        pdf.addImage(
                            image.data,
                            'JPEG',
                            0,
                            0,
                            image.width,
                            image.height
                        );
                    }

                    completed++;
                } catch (error) {
                    failures.push(i + 1);
                    console.error('Image failed:', i + 1, error);
                }

                progress.value =
                    ((i + 1) / images.length) * 90;

                await sleep(120);
            }

            if (!completed) {
                throw new Error('All image downloads failed.');
            }

            status.textContent = 'Creating final file...';

            if (format === 'zip') {
                const blob = await zip.generateAsync({
                    type: 'blob',
                    compression: 'STORE'
                });

                save(blob, chapterName() + '.zip');
            } else {
                pdf.save(chapterName() + '.pdf');
            }

            progress.value = 100;

            status.textContent =
                `Saved ${completed}/${images.length} images` +
                (failures.length
                    ? ` | Failed: ${failures.join(', ')}`
                    : ' | Complete!');

        } catch (error) {
            status.textContent = 'Error: ' + error.message;
            console.error(error);
        } finally {
            busy = false;
            buttons.forEach(b => b.disabled = false);
        }
    }

    $('#kk-load').onclick = async () => {
        if (busy) return;

        busy = true;
        buttons.forEach(b => b.disabled = true);

        try {
            await loadChapter();
        } finally {
            busy = false;
            buttons.forEach(b => b.disabled = false);
        }
    };

    $('#kk-zip').onclick = () => exportChapter('zip');
    $('#kk-pdf').onclick = () => exportChapter('pdf');

})();
