(() => {
    'use strict';
    const hash = document.getElementById('local-program-sha256');
    const output = document.getElementById('firmware-identity-result');
    const button = document.getElementById('firmware-identity-btn');
    async function json(url, options) {
        const response = await fetch(url, options);
        const data = await response.json();
        if (!response.ok) throw new Error(data.error || `HTTP ${response.status}`);
        return data;
    }
    async function refreshLocal() {
        try {
            const data = await json('/update/local-identity');
            hash.textContent = data.sha256;
            document.getElementById('current-version').textContent = 'V' + data.version;
        } catch (error) { hash.textContent = '查询失败：' + error.message; }
    }
    button.addEventListener('click', async () => {
        button.disabled = true;
        output.textContent = '正在查询并同步屏幕…';
        try {
            const data = await json('/update/firmware-identity', {
                method: 'POST', headers: {'Content-Type': 'application/json'},
                body: JSON.stringify({})
            });
            const lines = [];
            for (const [key, title] of [['power', 'Power Board Version'],
                ['interface1', 'Interface Board 1 Version'], ['interface2', 'Interface Board 2 Version'],
                ['linux', 'Linux Service Version']]) {
                const item = data[key] || {};
                const checksum = key === 'linux' ? `SHA-256: ${item.sha256 || '未提供'}` :
                    `CRC32: ${item.crc32 ? '0x' + item.crc32 : '未提供（旧固件或查询失败）'}`;
                lines.push(`${title}: ${item.version || 'Unavailable'}`, checksum, '');
            }
            for (const [key, message] of Object.entries(data.errors || {})) lines.push(`${key}: ${message}`);
            lines.push(data.screen_updated ? '已同步电源板第三页' : '电源板第三页未完成同步');
            output.textContent = lines.join('\n');
            if (data.linux) hash.textContent = data.linux.sha256;
        } catch (error) { output.textContent = '查询失败：' + error.message; }
        finally { button.disabled = false; }
    });
    refreshLocal();
})();
