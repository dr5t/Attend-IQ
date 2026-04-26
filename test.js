
    function navigateTo(url) {
        window.location.href = url;
    }

    document.addEventListener("DOMContentLoaded", () => {
        const video = document.getElementById('video');
        const canvas = document.getElementById('canvas');
        const border = document.getElementById('scanner-border');
        const statusText = document.getElementById('status-text');

        if (!video || !canvas || !border || !statusText) {
            console.error("Critical elements missing from DOM.");
            return;
        }

        let scanning = true;

        navigator.mediaDevices.getUserMedia({ video: { facingMode: "user" } })
            .then(stream => {
                video.srcObject = stream;
                console.log("Camera started");
            })
            .catch(err => {
                console.error("Camera Error", err);
                statusText.innerText = "Camera Access Denied by Browser Settings";
                statusText.classList.add('text-danger');
            });

        let currentLat = null;
        let currentLng = null;

        if ("geolocation" in navigator) {
            navigator.geolocation.getCurrentPosition(
                pos => {
                    currentLat = pos.coords.latitude;
                    currentLng = pos.coords.longitude;
                },
                err => {
                    console.warn("Location init error. Bypassing requirement for local testing.", err);
                },
                { enableHighAccuracy: true }
            );
        }


        const overlayCanvas = document.getElementById('overlay-mesh');
        const ctxOverlay = overlayCanvas ? overlayCanvas.getContext('2d') : null;
        let animationTime = 0;
        let meshState = 'idle';

        function drawFaceMesh() {
            if (!ctxOverlay || !scanning) {
                if (ctxOverlay) {
                    ctxOverlay.clearRect(0, 0, overlayCanvas.width, overlayCanvas.height);
                }
                if (scanning) requestAnimationFrame(drawFaceMesh);
                return;
            }


            overlayCanvas.width = overlayCanvas.offsetWidth || 300;
            overlayCanvas.height = overlayCanvas.offsetHeight || 300;

            ctxOverlay.clearRect(0, 0, overlayCanvas.width, overlayCanvas.height);

            let cw = overlayCanvas.width;
            let ch = overlayCanvas.height;
            let cx = cw / 2;
            let cy = ch / 2;


            let scale = 1.0 + Math.sin(animationTime * 0.05) * 0.03;
            let meshWidth = (cw * 0.6) * scale;
            let meshHeight = (ch * 0.75) * scale;


            const vertices = [
                [0.1, 0.4], [0.15, 0.6], [0.3, 0.85], [0.5, 0.95], [0.7, 0.85], [0.85, 0.6], [0.9, 0.4],
                [0.3, 0.35], [0.35, 0.32], [0.4, 0.35], [0.35, 0.38],
                [0.6, 0.35], [0.65, 0.32], [0.7, 0.35], [0.65, 0.38],
                [0.5, 0.35], [0.5, 0.55], [0.45, 0.65], [0.55, 0.65],
                [0.4, 0.75], [0.5, 0.72], [0.6, 0.75], [0.5, 0.82],
                [0.2, 0.2], [0.5, 0.15], [0.8, 0.2],
                [0.2, 0.5], [0.8, 0.5]
            ];

            const edges = [
                [0, 1], [1, 2], [2, 3], [3, 4], [4, 5], [5, 6],
                [7, 8], [8, 9], [9, 10], [10, 7],
                [11, 12], [12, 13], [13, 14], [14, 11],
                [15, 16], [16, 17], [17, 18], [18, 16],
                [19, 20], [20, 21], [21, 22], [22, 19],
                [23, 24], [24, 25], [23, 7], [25, 13], [24, 15],
                [0, 23], [6, 25], [1, 26], [2, 19], [4, 21], [5, 27],
                [26, 7], [27, 13], [26, 17], [27, 18], [9, 15], [11, 15],
                [17, 19], [18, 21], [16, 20]
            ];

            let pulseOpacity = 0.5 + Math.sin(animationTime * 0.1) * 0.3;


            const meshColors = {
                idle: { stroke: `rgba(0, 255, 255, ${0.3 + pulseOpacity * 0.25})`, fill: `rgba(0, 255, 255, ${0.6 + pulseOpacity * 0.3})`, nodeSize: 2 },
                challenge: { stroke: `rgba(218, 34, 255, ${0.4 + pulseOpacity * 0.3})`, fill: `rgba(218, 34, 255, ${0.7 + pulseOpacity * 0.25})`, nodeSize: 2.5 },
                success: { stroke: `rgba(25, 135, 84, ${0.5 + pulseOpacity * 0.3})`, fill: `rgba(25, 255, 120, ${0.8 + pulseOpacity * 0.2})`, nodeSize: 3 },
                intruder: { stroke: `rgba(220, 53, 69, ${0.5 + pulseOpacity * 0.4})`, fill: `rgba(255, 50, 50, ${0.8 + pulseOpacity * 0.2})`, nodeSize: 3 }
            };
            let colors = meshColors[meshState] || meshColors.idle;

            ctxOverlay.strokeStyle = colors.stroke;
            ctxOverlay.fillStyle = colors.fill;
            ctxOverlay.lineWidth = meshState === 'success' ? 2 : 1.5;

            let mappedPoints = vertices.map(p => {
                let px = cx + (p[0] - 0.5) * meshWidth;
                let py = cy + (p[1] - 0.5) * meshHeight;
                return [px, py];
            });

            ctxOverlay.beginPath();
            edges.forEach(edge => {
                let p1 = mappedPoints[edge[0]];
                let p2 = mappedPoints[edge[1]];
                ctxOverlay.moveTo(p1[0], p1[1]);
                ctxOverlay.lineTo(p2[0], p2[1]);
            });
            ctxOverlay.stroke();

            mappedPoints.forEach(p => {
                ctxOverlay.beginPath();
                ctxOverlay.arc(p[0], p[1], colors.nodeSize, 0, Math.PI * 2);
                ctxOverlay.fill();
            });
            ctxOverlay.font = '10px monospace';
            ctxOverlay.textAlign = 'center';
            const labels = { idle: 'SCANNING...', challenge: 'VERIFYING', success: 'MATCHED ✓', intruder: 'UNKNOWN ✕' };
            ctxOverlay.fillText(labels[meshState] || 'SCANNING...', cx, ch - 10);

            animationTime++;
            requestAnimationFrame(drawFaceMesh);
        }
        drawFaceMesh();

        setInterval(() => {
            if (!scanning) return;
            if (video.readyState !== video.HAVE_ENOUGH_DATA) return;

            const context = canvas.getContext('2d');
            const maxWidth = 480;
            const scale = Math.min(1.0, maxWidth / video.videoWidth);
            canvas.width = Math.floor(video.videoWidth * scale);
            canvas.height = Math.floor(video.videoHeight * scale);

            if (canvas.width === 0) return;

            context.drawImage(video, 0, 0, canvas.width, canvas.height);

            canvas.toBlob(blob => {
                if (!blob) return;

                const formData = new FormData();
                formData.append('image', blob, 'scan.jpg');
                formData.append('latitude', currentLat);
                formData.append('longitude', currentLng);

                const entryType = document.querySelector('input[name="entry_type_global"]:checked').value;
                formData.append('entry_type', entryType);

                fetch("{{ url_for('smart_login.global_face_login') }}", {
                    method: 'POST',
                    body: formData
                })
                    .then(res => res.json())
                    .then(data => {
                        if (data.status === 'success') {
                            scanning = false;
                            meshState = 'success';
                            border.className = 'scanner-border scan-success';
                            statusText.innerText = "Access Granted!";
                            statusText.className = 'mt-3 h5 text-success';
                            setTimeout(() => { window.location.href = data.redirect; }, 1000);
                            return;
                        }
                        if (data.status === 'challenge') {
                            meshState = 'challenge';
                            border.className = 'scanner-border scan-loading';
                            statusText.innerText = data.message;
                            statusText.className = 'mt-3 h5 text-info';
                            return;
                        }

                        if (data.status === 'fail') {
                            border.className = 'scanner-border scan-idle';

                            if (data.code === 'unknown_face') {
                                meshState = 'intruder';
                                statusText.innerText = "INTRUDER ALERT DETECTED";
                                statusText.className = 'mt-3 h5 text-danger';
                                document.body.classList.add('intruder-mode');

                                scanning = false;
                                setTimeout(() => {
                                    scanning = true;
                                    meshState = 'idle';
                                    statusText.innerText = "Guide me...";
                                    statusText.className = 'mt-3 h5 text-white';
                                    document.body.classList.remove('intruder-mode');
                                }, 3000);
                            } else if (data.code === 'verifying_face') {
                                statusText.innerText = data.message;
                                statusText.className = 'mt-3 h5 text-warning';
                                document.body.classList.remove('intruder-mode');
                            } else {
                                statusText.innerText = data.message;
                                statusText.className = 'mt-3 h5 text-white';
                                document.body.classList.remove('intruder-mode');
                            }
                        }
                    })
                    .catch(err => console.error("Fetch Error:", err));

            }, 'image/jpeg');

        }, 400); // Reduced delay for speed
    });

