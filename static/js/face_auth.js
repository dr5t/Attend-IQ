(function () {
    'use strict';

    const root = document.querySelector('[data-camera-role]');
    if (!root) return;

    const mode = root.dataset.cameraRole;
    const loginMode = mode === 'login';
    const video = document.getElementById('authVideo');
    const guide = document.getElementById('authGuide');
    const status = document.getElementById('authStatus');
    const retryBtn = document.getElementById('retryCamera');
    const passwordBtn = document.getElementById('passwordFallback');
    const consentBox = document.getElementById('cameraConsent');
    const csrf = root.dataset.csrf;
    const endpoints = {
        login: root.dataset.loginUrl,
        enroll: root.dataset.enrollUrl,
        verify: root.dataset.verifyUrl,
        password: root.dataset.passwordUrl
    };

    let stream = null;
    let inFlight = false;
    let active = false;
    let successes = 0;
    let captured = null;
    let loopTimer = null;
    let locked = false;

    function say(text, state) {
        status.textContent = text;
        if (state) root.dataset.state = state;
    }

    function stopCamera() {
        active = false;
        window.clearTimeout(loopTimer);
        loopTimer = null;
        if (stream) stream.getTracks().forEach(track => track.stop());
        stream = null;
        if (video) video.srcObject = null;
    }

    window.addEventListener('pagehide', stopCamera);

    function cameraMessage(error) {
        switch (error && error.name) {
            case 'NotAllowedError':
            case 'SecurityError':
                return 'Camera permission denied. Allow camera access in your browser settings.';
            case 'NotFoundError':
            case 'OverconstrainedError':
                return 'No camera detected. Connect a camera or use password login.';
            case 'NotReadableError':
            case 'AbortError':
                return 'Camera is already in use by another app. Close it and retry.';
            default:
                return 'Camera unavailable. Check the device and retry.';
        }
    }

    async function startCamera() {
        if (!navigator.mediaDevices || !navigator.mediaDevices.getUserMedia) {
            say('Camera access requires a modern browser on localhost or HTTPS. Use password login.');
            return;
        }
        if (consentBox && !consentBox.checked) {
            say('Confirm biometric consent before starting the camera.');
            return;
        }
        stopCamera();
        retryBtn.disabled = true;
        say('Requesting camera access…', 'scanning');
        try {
            stream = await navigator.mediaDevices.getUserMedia({
                video: { facingMode: 'user', width: { ideal: 640 }, height: { ideal: 480 } }, audio: false
            });
            video.srcObject = stream;
            active = true;
            say(mode === 'enroll' ? 'Camera ready. Align your face inside the guide.' : 'Camera ready. Look straight at the camera.',
                'scanning');
            scheduleNext(400);
        } catch (error) {
            say(cameraMessage(error), 'error');
            retryBtn.disabled = false;
        }
    }

    function scheduleNext(delay) {
        window.clearTimeout(loopTimer);
        if (!active) return;
        loopTimer = window.setTimeout(tick, delay);
    }

    function grabFrame() {
        if (!video.videoWidth) return Promise.resolve(null);
        const width = Math.min(480, video.videoWidth);
        const height = Math.round(video.videoHeight * width / video.videoWidth);
        const canvas = document.createElement('canvas');
        canvas.width = width;
        canvas.height = height;
        const ctx = canvas.getContext('2d');
        // Mirror the frame so the preview matches the user, then mirror the box back for overlay alignment.
        ctx.translate(width, 0);
        ctx.scale(-1, 1);
        ctx.drawImage(video, 0, 0, width, height);
        return new Promise(resolve => canvas.toBlob(resolve, 'image/jpeg', 0.85));
    }

    function setGuide(box) {
        if (!guide) return;
        if (!box) {
            guide.style.left = '26%';
            guide.style.top = '12%';
            guide.style.width = '48%';
            guide.style.height = '76%';
            return;
        }
        const frame = guide.parentElement;
        const vw = video.videoWidth;
        const vh = video.videoHeight;
        const shown = Math.max(frame.clientWidth / vw, frame.clientHeight / vh);
        const offsetX = (frame.clientWidth - vw * shown) / 2;
        const offsetY = (frame.clientHeight - vh * shown) / 2;
        const pad = Math.max(box[2] - box[0], box[3] - box[1]) * 0.25;
        const left = frame.clientWidth - (box[2] * shown + offsetX);
        const top = box[1] * shown + offsetY;
        const right = frame.clientWidth - (box[0] * shown + offsetX);
        const bottom = box[3] * shown + offsetY;
        guide.style.left = Math.max(0, (left - pad) / frame.clientWidth * 100) + '%';
        guide.style.top = Math.max(0, (top - pad) / frame.clientHeight * 100) + '%';
        guide.style.width = Math.min(100, (right - left + pad * 2) / frame.clientWidth * 100) + '%';
        guide.style.height = Math.min(100, (bottom - top + pad * 2) / frame.clientHeight * 100) + '%';
    }

    async function post(url, blob) {
        const data = new FormData();
        data.append('photo', blob, 'frame.jpg');
        data.append('captured_at', String(captured));
        if (loginMode) data.append('start', '1');
        if (consentBox && consentBox.checked) data.append('consent', 'yes');
        const response = await fetch(url, {
            method: 'POST', credentials: 'same-origin', body: data, headers: { 'X-CSRF-Token': csrf }
        });
        return { ok: response.ok, result: await response.json() };
    }

    function applyBox(result) {
        if (result.box) setGuide(result.box);
    }

    function finish(redirect) {
        active = false;
        if (stream) stream.getTracks().forEach(track => track.stop());
        stream = null;
        say('Authentication successful. Opening your dashboard…', 'success');
        window.setTimeout(() => window.location.assign(redirect), 350);
    }

    async function tick() {
        if (!active || inFlight || locked) return;
        if (video.readyState < 2) return scheduleNext(250);
        inFlight = true;
        let nextDelay = 450;
        try {
            const blob = await grabFrame();
            if (!blob) return scheduleNext(250);
            captured = Date.now();
            const url = mode === 'login' ? endpoints.login : endpoints.verify;
            const { ok, result } = await post(url, blob);
            applyBox(result);
            if (result.status === 'redirect') {
                stopCamera();
                say(result.message || 'Face detected. Complete live verification.', 'challenge');
                window.location.assign(result.url);
                return;
            }
            if (result.status === 'success') {
                finish(result.redirect);
                return;
            }
            if (result.status === 'challenge') {
                successes = mode === 'enroll' ? successes + 1 : 0;
                say(result.message || 'Hold steady.', 'challenge');
                nextDelay = 350;
            } else if (result.status === 'error') {
                if (result.code === 'duplicate' || result.code === 'locked' || result.code === 'account_blocked') {
                    locked = true;
                    stopCamera();
                    say(result.message, 'error');
                    retryBtn.disabled = result.code === 'duplicate';
                    return;
                }
                if (result.code === 'timeout') {
                    say(result.message, 'error');
                    nextDelay = 800;
                } else {
                    say(result.message || 'Verification stopped.', 'error');
                    stopCamera();
                    retryBtn.disabled = false;
                    return;
                }
            } else {
                if (result.code === 'quality') nextDelay = 400;
                say(result.message || 'Face not recognized. Retry or use password login.', result.code === 'not_found' ? 'warning' : 'quality');
            }
            if (mode !== 'enroll') successes = 0;
        } catch (error) {
            say('Connection to the server failed. Retry the camera.', 'error');
            stopCamera();
            retryBtn.disabled = false;
            return;
        } finally {
            inFlight = false;
        }
        scheduleNext(nextDelay);
    }

    if (consentBox) {
        consentBox.addEventListener('change', () => {
            if (consentBox.checked) {
                locked = false;
                startCamera();
            } else {
                stopCamera();
                retryBtn.disabled = false;
                say('Confirm biometric consent before starting the camera.', 'warning');
            }
        });
    }

    retryBtn.addEventListener('click', () => {
        locked = false;
        startCamera();
    });

    passwordBtn.addEventListener('click', () => {
        stopCamera();
        window.location.assign(endpoints.password);
    });

    startCamera();
})();
