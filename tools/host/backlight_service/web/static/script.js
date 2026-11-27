/**
 * LogManager handles log storage, virtual rendering (limiting DOM nodes), 
 * search filtering, and highlighting.
 */
class LogManager {
    constructor(containerId, maxLines = 1000) {
        this.container = document.getElementById(containerId);
        this.maxLines = maxLines;
        this.allLogs = [];
        this.filter = '';
        this.autoScroll = true;

        if (this.container) {
            this.container.addEventListener('scroll', () => {
                const { scrollTop, scrollHeight, clientHeight } = this.container;
                this.autoScroll = (scrollTop + clientHeight >= scrollHeight - 20);
            });
        }
    }

    _createLogElement(log) {
        const lineEl = document.createElement('div');
        lineEl.className = `log-line ${log.type}`;

        let content = log.text
            .replace(/&/g, "&amp;")
            .replace(/</g, "&lt;")
            .replace(/>/g, "&gt;")
            .replace(/"/g, "&quot;")
            .replace(/'/g, "&#039;");

        content = content.replace(/\(Duration: ([\d.]+)s\)/, '<span class="duration">(耗时: $1s)</span>');

        if (this.filter) {
            const escapedFilter = this.filter.replace(/[.*+?^${}()|[\]\\]/g, '\\$&');
            const regex = new RegExp(`(${escapedFilter})`, 'gi');
            content = content.replace(regex, '<mark>$1</mark>');
        }

        lineEl.innerHTML = content;
        return lineEl;
    }

    addLog(text, type = 'info') {
        if (text === null) return;

        const logEntry = { text, type, timestamp: new Date().toLocaleTimeString() };
        this.allLogs.push(logEntry);

        if (this.allLogs.length > this.maxLines * 5) {
            this.allLogs.shift();
        }

        // 无过滤时增量追加，避免全量重建 DOM
        if (!this.filter && this.container) {
            this.container.appendChild(this._createLogElement(logEntry));

            // 超出显示上限时移除最早的 DOM 节点
            while (this.container.childNodes.length > this.maxLines) {
                this.container.removeChild(this.container.firstChild);
            }

            if (this.autoScroll) {
                this.container.scrollTop = this.container.scrollHeight;
            }
            return;
        }

        this.render();
    }

    clear() {
        this.allLogs = [];
        if (this.container) this.container.innerHTML = '';
    }

    setFilter(filter) {
        this.filter = filter.toLowerCase();
        this.render();
    }

    render() {
        if (!this.container) return;

        const filtered = this.filter
            ? this.allLogs.filter(log => log.text.toLowerCase().includes(this.filter))
            : this.allLogs;

        const displayLogs = filtered.slice(-this.maxLines);

        const fragment = document.createDocumentFragment();
        displayLogs.forEach(log => fragment.appendChild(this._createLogElement(log)));

        this.container.innerHTML = '';
        this.container.appendChild(fragment);

        if (this.autoScroll) {
            this.container.scrollTop = this.container.scrollHeight;
        }
    }
}

document.addEventListener('DOMContentLoaded', function () {
    // --- 0. Auth Check ---
    const token = localStorage.getItem('gcv5_token');
    if (!token && window.location.pathname !== '/login_page') {
        window.location.href = '/login_page';
        return;
    }

    // Wrap fetch to include Authorization header
    const originalFetch = window.fetch;
    window.fetch = function () {
        let [url, config] = arguments;
        if (token) {
            config = config || {};
            config.headers = config.headers || {};
            config.headers['Authorization'] = `Bearer ${token}`;
        }
        return originalFetch(url, config).then(response => {
            if (response.status === 401) {
                localStorage.removeItem('gcv5_token');
                window.location.href = '/login_page';
            }
            return response;
        });
    };

    console.log('App initialized');

    // --- 1. Global Managers & State ---
    const fgLogManager = new LogManager('console-output');
    const bgLogManager = new LogManager('bg-console-output');
    const bg2LogManager = new LogManager('bg2-console-output');

    function logManagerForMode(mode) {
        if (mode === 'fg') return fgLogManager;
        if (mode === 'bg2') return bg2LogManager;
        return bgLogManager;
    }
    const EXPLORER_WIDTH_KEY = 'gcv5_explorer_width';
    const CONFIG_WIDTH_KEY = 'gcv5_config_width';
    const EXPLORER_EXPANDED_KEY = 'gcv5_explorer_expanded';
    let currentFile = null;
    let selectedPaths = new Set();
    let lastClickedPath = null;
    let currentFilter = '';
    let lastFilePaths = [];
    let lastGlobalFilePaths = [];
    const GLOBAL_SCRIPTS_DIR = 'lua_scripts_global';
    let savedContent = '';
    let isDirty = false;
    let suppressDirty = false;
    let pendingUploadDest = '';
    let explorerClipboard = { mode: 'copy', paths: [] };
    let expandedPaths = new Set();
    try {
        const storedExpanded = JSON.parse(localStorage.getItem(EXPLORER_EXPANDED_KEY) || '[]');
        if (Array.isArray(storedExpanded)) expandedPaths = new Set(storedExpanded);
    } catch (e) { /* 忽略损坏的本地缓存 */ }
    let currentImageList = [];
    let currentImageFolders = [];
    let imageBrowsePath = '';
    let dataCharts = []; // 改为数组存储多个图表实例
    let tabSession = null;
    let breakpointsByPath = {};
    let debugLineHandle = null;
    let debugRunPath = null;
    let lastDebugPause = null;

    // --- 2. Editor Initialization ---
    const textarea = document.getElementById('lua-code');
    if (window.GCV5Editor && window.CodeMirror && textarea) {
        editor = GCV5Editor.createCodeMirror(textarea, {
            theme: 'material-darker',
            onSave: function () { saveFile(); },
            onFormatResult: onFormatResult,
            gutters: ['cm-breakpoints', 'CodeMirror-linenumbers']
        });
        GCV5Editor.bindStatusBar(editor, {
            cursorEl: document.getElementById('editor-status-cursor'),
            langEl: document.getElementById('editor-status-lang')
        });
    } else if (window.CodeMirror && textarea) {
        editor = CodeMirror.fromTextArea(textarea, {
            mode: 'lua',
            theme: 'material-darker',
            lineNumbers: true,
            indentUnit: 4,
            matchBrackets: true
        });
    } else {
        editor = {
            getValue: () => (textarea ? textarea.value : ''),
            setValue: (v) => { if (textarea) textarea.value = v || ''; },
            refresh: () => { }
        };
    }

    function updateDirtyFromEditor() {
        if (tabSession) return;
        if (suppressDirty) return;
        isDirty = editor.getValue() !== savedContent;
        updateDirtyVisuals();
    }
    if (editor && typeof editor.on === 'function' && !window.GCV5Editor) {
        editor.on('change', updateDirtyFromEditor);
    } else if (textarea && !window.GCV5Editor) {
        textarea.addEventListener('input', updateDirtyFromEditor);
    }

    // --- 3. UI Components & Resizing ---
    const mainContent = document.querySelector('.main-content');
    const filePanel = document.querySelector('.file-explorer-panel');
    const sidebarResizer = document.getElementById('sidebar-resizer');
    const editorWrapper = document.querySelector('.editor-container-wrapper');
    const editorResizer = document.getElementById('editor-resizer');
    const configPanel = document.querySelector('.config-panel');

    // Sidebar Resizer (between File Explorer and Editor)
    if (sidebarResizer && filePanel && mainContent) {
        const savedWidth = parseInt(localStorage.getItem(EXPLORER_WIDTH_KEY) || '', 10);
        if (savedWidth >= 150 && savedWidth <= 500) {
            filePanel.style.width = `${savedWidth}px`;
            filePanel.style.flex = `0 0 ${savedWidth}px`;
        }

        let isDragging = false;
        sidebarResizer.addEventListener('mousedown', (e) => {
            isDragging = true;
            document.body.style.cursor = 'col-resize';
            document.body.style.userSelect = 'none';
        });

        document.addEventListener('mousemove', (e) => {
            if (!isDragging) return;
            const newWidth = e.clientX - mainContent.getBoundingClientRect().left;
            if (newWidth > 150 && newWidth < 500) {
                filePanel.style.width = `${newWidth}px`;
                filePanel.style.flex = `0 0 ${newWidth}px`;
            }
        });

        document.addEventListener('mouseup', () => {
            if (isDragging) {
                isDragging = false;
                document.body.style.cursor = '';
                document.body.style.userSelect = '';
                const w = parseInt(filePanel.style.width, 10);
                if (w >= 150 && w <= 500) {
                    localStorage.setItem(EXPLORER_WIDTH_KEY, String(w));
                }
            }
        });
    }

    // 拖动分隔条时改右侧配置面板宽度，编辑器占满剩余空间
    function applyConfigPanelWidth(w) {
        if (!configPanel) return;
        configPanel.style.width = `${w}px`;
        configPanel.style.flex = `0 0 ${w}px`;
    }
    if (editorResizer && editorWrapper && mainContent && configPanel) {
        const savedCfgW = parseInt(localStorage.getItem(CONFIG_WIDTH_KEY) || '', 10);
        if (savedCfgW >= 300 && savedCfgW <= 560) {
            applyConfigPanelWidth(savedCfgW);
        }

        let isDragging = false;
        editorResizer.addEventListener('mousedown', (e) => {
            isDragging = true;
            document.body.style.cursor = 'col-resize';
            document.body.style.userSelect = 'none';
        });

        document.addEventListener('mousemove', (e) => {
            if (!isDragging) return;
            const mainRight = mainContent.getBoundingClientRect().right;
            const newWidth = mainRight - e.clientX;
            if (newWidth >= 300 && newWidth <= 560) {
                applyConfigPanelWidth(newWidth);
                if (editor && typeof editor.refresh === 'function') editor.refresh();
            }
        });

        document.addEventListener('mouseup', () => {
            if (isDragging) {
                isDragging = false;
                document.body.style.cursor = '';
                document.body.style.userSelect = '';
                const w = parseInt(configPanel.style.width, 10);
                if (w >= 300 && w <= 560) {
                    localStorage.setItem(CONFIG_WIDTH_KEY, String(w));
                }
            }
        });
    }

    // --- 4. Tab Switching Logic ---
    const consoleTabs = document.querySelectorAll('.console-tab[data-target]');
    const consoleContents = document.querySelectorAll('.console-content');

    // Bottom console tabs
    function switchBottomTab(targetId) {
        consoleTabs.forEach(t => {
            if (t.dataset.target === targetId) t.classList.add('active');
            else t.classList.remove('active');
        });
        consoleContents.forEach(c => {
            if (c.id === targetId) c.classList.add('active');
            else c.classList.remove('active');
        });
    }

    consoleTabs.forEach(tab => {
        tab.onclick = () => {
            switchBottomTab(tab.dataset.target);
        };
    });

    // Right panel tabs
    const rightTabs = document.querySelectorAll('.console-tab[data-right-target]');
    const rightContents = document.querySelectorAll('.right-panel-content');
    const refreshChartBtnRight = document.getElementById('refresh-chart-btn-right');

    rightTabs.forEach(tab => {
        tab.onclick = () => {
            const target = tab.dataset.rightTarget;
            rightTabs.forEach(t => t.classList.remove('active'));
            tab.classList.add('active');

            rightContents.forEach(c => {
                if (c.id === target) c.classList.add('active');
                else c.classList.remove('active');
            });

            if (refreshChartBtnRight) {
                refreshChartBtnRight.style.display = target === 'chart-content' ? 'inline-block' : 'none';
            }

            if (target === 'pattern-content') {
                loadImages();
            }

            if (target === 'chart-content' && currentFile && currentFile.endsWith('.csv')) {
                renderChartFromCsv(currentFile);
            }
        };
    });

    // --- 5. Log & Chart Controls ---
    const logSearchInput = document.getElementById('log-search');
    if (logSearchInput) {
        logSearchInput.addEventListener('input', (e) => {
            const val = e.target.value;
            fgLogManager.setFilter(val);
            bgLogManager.setFilter(val);
            bg2LogManager.setFilter(val);
        });
    }

    const clearLogsBtn = document.getElementById('clear-logs-btn');
    if (clearLogsBtn) {
        clearLogsBtn.onclick = () => {
            const activeTab = document.querySelector('.console-tab.active[data-target]');
            if (activeTab) {
                const target = activeTab.dataset.target;
                if (target === 'console-output') fgLogManager.clear();
                else if (target === 'bg2-console-output') bg2LogManager.clear();
                else bgLogManager.clear();
            }
        };
    }

    if (refreshChartBtnRight) {
        refreshChartBtnRight.onclick = () => {
            if (currentFile && currentFile.endsWith('.csv')) {
                renderChartFromCsv(currentFile);
            } else {
                alert('请先在左侧选择一个 CSV 文件');
            }
        };
    }

    function renderChartFromCsv(filename) {
        const chartContent = document.getElementById('chart-content');
        const container = document.getElementById('multi-chart-container');

        const loadingOverlay = document.createElement('div');
        loadingOverlay.id = 'chart-loading-overlay';
        loadingOverlay.innerHTML = '<div style="position:fixed; top:50%; right:180px; transform:translate(50%,-50%); background:rgba(255,255,255,0.9); padding:15px; border-radius:8px; box-shadow:0 4px 12px rgba(0,0,0,0.15); z-index:1000; font-weight:bold; color:#1890ff; border:1px solid #1890ff;">正在解析多维数据...</div>';
        document.body.appendChild(loadingOverlay);

        fetch(`/files/${filename}`)
            .then(res => res.json())
            .then(data => {
                const csvContent = data.content;
                const lines = csvContent.trim().split('\n');
                if (lines.length < 2) {
                    if (loadingOverlay.parentNode) loadingOverlay.parentNode.removeChild(loadingOverlay);
                    return alert('CSV 文件内容不足以绘图');
                }

                const headers = lines[0].split(',');
                if (headers.length < 2) {
                    if (loadingOverlay.parentNode) loadingOverlay.parentNode.removeChild(loadingOverlay);
                    return alert('CSV 格式错误：至少需要两列数据');
                }

                // 清理旧图表
                dataCharts.forEach(chart => chart.destroy());
                dataCharts = [];
                container.innerHTML = '';

                // --- 采样优化逻辑 ---
                const MAX_DISPLAY_POINTS = 2000;
                const totalPoints = lines.length - 1;
                const step = Math.max(1, Math.ceil(totalPoints / MAX_DISPLAY_POINTS));

                const labels = [];
                for (let i = 1; i < lines.length; i += step) {
                    labels.push(lines[i].split(',')[0]);
                }

                // 为除第一列外的每一列创建独立图表
                for (let colIndex = 1; colIndex < headers.length; colIndex++) {
                    const colName = headers[colIndex];
                    const colData = [];

                    for (let i = 1; i < lines.length; i += step) {
                        const values = lines[i].split(',');
                        const val = parseFloat(values[colIndex]);
                        colData.push(isNaN(val) ? null : val);
                    }

                    // 创建图表卡片容器
                    const chartCard = document.createElement('div');
                    chartCard.className = 'panel-section';
                    chartCard.style.padding = '10px';
                    chartCard.style.height = '280px';
                    chartCard.style.display = 'flex';
                    chartCard.style.flexDirection = 'column';

                    const title = document.createElement('div');
                    title.className = 'panel-header';
                    title.style.marginBottom = '5px';
                    title.style.fontSize = '13px';
                    title.innerHTML = `<span>📊 ${colName}</span><span style="font-size:10px; color:#999;">采样率: 1/${step}</span>`;

                    const canvasWrapper = document.createElement('div');
                    canvasWrapper.style.flex = '1';
                    canvasWrapper.style.minHeight = '0';
                    canvasWrapper.style.position = 'relative';

                    const canvas = document.createElement('canvas');
                    canvasWrapper.appendChild(canvas);
                    chartCard.appendChild(title);
                    chartCard.appendChild(canvasWrapper);
                    container.appendChild(chartCard);

                    // 实例化 Chart.js
                    const chart = new Chart(canvas, {
                        type: 'line',
                        data: {
                            labels: labels,
                            datasets: [{
                                label: colName,
                                data: colData,
                                borderColor: colIndex % 2 === 1 ? '#1890ff' : '#52c41a',
                                backgroundColor: colIndex % 2 === 1 ? 'rgba(24, 144, 255, 0.05)' : 'rgba(82, 196, 26, 0.05)',
                                borderWidth: 1.5,
                                tension: 0,
                                fill: true,
                                pointRadius: step > 5 ? 0 : 2,
                                borderJoinStyle: 'round'
                            }]
                        },
                        options: {
                            animation: false,
                            responsive: true,
                            maintainAspectRatio: false,
                            spanGaps: true,
                            normalized: true,
                            plugins: {
                                legend: { display: false },
                                tooltip: { enabled: true, mode: 'index', intersect: false }
                            },
                            scales: {
                                y: {
                                    beginAtZero: false,
                                    grid: { color: '#f5f5f5' },
                                    ticks: { font: { size: 10 } }
                                },
                                x: {
                                    grid: { display: false },
                                    ticks: {
                                        font: { size: 10 },
                                        maxRotation: 0,
                                        autoSkip: true,
                                        maxTicksLimit: 8
                                    }
                                }
                            },
                            interaction: { intersect: false, mode: 'index' }
                        }
                    });
                    dataCharts.push(chart);
                }

                if (loadingOverlay.parentNode) loadingOverlay.parentNode.removeChild(loadingOverlay);
            })
            .catch(err => {
                if (loadingOverlay.parentNode) loadingOverlay.parentNode.removeChild(loadingOverlay);
                console.error('Chart rendering error:', err);
                alert('加载 CSV 失败: ' + err);
            });
    }

    // --- 6. File Explorer Logic ---
    const fileListContainer = document.getElementById('file-list');
    const globalFileList = document.getElementById('global-file-list');
    const globalExplorer = document.getElementById('global-explorer');
    const contextMenu = document.getElementById('context-menu');
    const fileFilterInput = document.getElementById('file-filter');
    const fileUploadBtn = document.getElementById('upload-btn');
    const fileUploadInput = document.getElementById('file-upload-input');

    function isGlobalPath(path) {
        return path === GLOBAL_SCRIPTS_DIR
            || (typeof path === 'string' && path.startsWith(GLOBAL_SCRIPTS_DIR + '/'));
    }

    function allTreeContainers() {
        return [fileListContainer, globalFileList].filter(Boolean);
    }

    function isOverGlobalExplorer(target) {
        return !!(globalExplorer && target && globalExplorer.contains(target));
    }

    function focusedTree() {
        const ae = document.activeElement;
        if (globalFileList && (ae === globalFileList || globalFileList.contains(ae))) return globalFileList;
        return fileListContainer;
    }

    function focusTree(fromEl) {
        const tree = (fromEl && fromEl.closest) ? fromEl.closest('.file-tree') : null;
        const target = tree || fileListContainer;
        if (target) target.focus({ preventScroll: true });
    }

    function onEditorTabActive(tab) {
        currentFile = tab ? tab.path : null;
        const readOnly = !!(tab && tab.readOnly) || isGlobalPath(currentFile);
        const roEl = document.getElementById('editor-status-ro');
        if (roEl) roEl.hidden = !readOnly;
        if (tab && tab.path && tab.path.endsWith('init_code/config.lua')) {
            populateInputsFromConfig(tab.content);
        }
        const activeRightTab = document.querySelector('.console-tab.active[data-right-target]');
        if (tab && tab.path && tab.path.endsWith('.csv') && activeRightTab && activeRightTab.dataset.rightTarget === 'chart-content') {
            renderChartFromCsv(tab.path);
        }
        updateSelectionVisuals();
        updateDirtyVisuals();
        refreshBreakpointGutters();
        applyDebugPauseUi(lastDebugPause);
        if (editor && editor.refresh) editor.refresh();
    }

    if (window.GCV5Editor && editor && typeof editor.setOption === 'function') {
        tabSession = GCV5Editor.createTabSession(editor, {
            tabsEl: document.getElementById('editor-tabs'),
            pathEl: document.getElementById('editor-status-path'),
            onActiveChange: onEditorTabActive,
            onDirtyChange: updateDirtyVisuals
        });
    }

    document.addEventListener('click', () => {
        if (contextMenu) contextMenu.style.display = 'none';
    });

    function persistExpanded() {
        try {
            localStorage.setItem(EXPLORER_EXPANDED_KEY, JSON.stringify([...expandedPaths]));
        } catch (e) { /* ignore */ }
    }

    function encodeFileUrl(path) {
        return '/files/' + String(path).split('/').filter(Boolean).map(encodeURIComponent).join('/');
    }

    function parentPath(path) {
        if (!path) return '';
        const i = path.lastIndexOf('/');
        return i < 0 ? '' : path.slice(0, i);
    }

    function baseName(path) {
        if (!path) return '';
        const i = path.lastIndexOf('/');
        return i < 0 ? path : path.slice(i + 1);
    }

    function joinPath(folder, name) {
        return folder ? `${folder}/${name}` : name;
    }

    function fileIcon(name, isFolder, expanded) {
        if (isFolder) return expanded ? '📂' : '📁';
        const ext = (String(name).split('.').pop() || '').toLowerCase();
        if (ext === 'lua') return '📜';
        if (ext === 'csv') return '📊';
        if (['png', 'jpg', 'jpeg', 'bmp', 'gif', 'webp'].includes(ext)) return '🖼️';
        if (ext === 'bin') return '📦';
        if (ext === 'json') return '🧾';
        if (ext === 'txt' || ext === 'md') return '📝';
        return '📄';
    }

    function markClean(content) {
        savedContent = content == null ? editor.getValue() : content;
        isDirty = false;
        if (tabSession) tabSession.markClean(currentFile, savedContent);
        updateDirtyVisuals();
    }

    function updateDirtyVisuals() {
        const dirtySet = tabSession
            ? tabSession.dirtyPaths()
            : new Set(isDirty && currentFile ? [currentFile] : []);
        allTreeContainers().forEach((tree) => {
            tree.querySelectorAll('.tree-content').forEach(el => {
                el.classList.toggle('dirty', dirtySet.has(el.dataset.path));
            });
        });
        const saveBtn = document.getElementById('save-file-btn');
        const formatBtn = document.getElementById('format-file-btn');
        if (saveBtn) {
            const readOnly = isGlobalPath(currentFile);
            saveBtn.classList.toggle('readonly', readOnly);
            saveBtn.classList.toggle('dirty', !readOnly && (currentFile ? dirtySet.has(currentFile) : dirtySet.size > 0));
            saveBtn.title = readOnly ? '全局库文件只读' : '保存';
        }
        if (formatBtn) {
            const readOnly = isGlobalPath(currentFile);
            formatBtn.classList.toggle('readonly', readOnly);
            formatBtn.title = readOnly ? '全局库文件只读' : '格式化 (Shift+Alt+F)';
        }
    }

    function confirmDiscardIfNeeded(nextPath) {
        if (tabSession) return true;
        if (!isDirty) return true;
        if (nextPath && currentFile === nextPath) return true;
        return confirm('当前文件有未保存的修改，确定要丢弃吗？');
    }

    window.addEventListener('beforeunload', (e) => {
        const dirty = tabSession ? tabSession.isAnyDirty() : isDirty;
        if (!dirty) return;
        e.preventDefault();
        e.returnValue = '';
    });

    function selectedFolderPath() {
        if (selectedPaths.size === 1) {
            const path = [...selectedPaths][0];
            if (isGlobalPath(path)) return '';
            const el = findContentEl(path);
            if (el && el.dataset.type === 'folder') return path;
            return parentPath(path);
        }
        return '';
    }

    function findContentEl(path) {
        for (const tree of allTreeContainers()) {
            const el = Array.from(tree.querySelectorAll('.tree-content'))
                .find(node => node.dataset.path === path);
            if (el) return el;
        }
        return null;
    }

    function getVisibleContentEls(tree) {
        const root = tree || focusedTree() || fileListContainer;
        if (!root) return [];
        return Array.from(root.querySelectorAll('.tree-content'))
            .filter(el => el.offsetParent !== null);
    }

    function expandAncestors(path) {
        if (!path) return;
        const parts = path.split('/');
        let acc = '';
        for (let i = 0; i < parts.length - 1; i++) {
            acc = acc ? `${acc}/${parts[i]}` : parts[i];
            expandedPaths.add(acc);
        }
        persistExpanded();
    }

    function remapPathPrefix(oldPath, newPath, value) {
        if (value === oldPath) return newPath;
        if (value && value.startsWith(oldPath + '/')) return newPath + value.slice(oldPath.length);
        return value;
    }

    function nodeMatches(node, filter) {
        if (!filter) return true;
        return node.name.toLowerCase().includes(filter) || node.path.toLowerCase().includes(filter);
    }

    function folderHasMatch(node, filter) {
        if (!filter) return true;
        if (nodeMatches(node, filter)) return true;
        if (!node.children) return false;
        return Object.values(node.children).some(child => folderHasMatch(child, filter));
    }

    function loadFileList() {
        Promise.all([
            fetch('/files').then(response => response.json()),
            fetch('/files?root=' + encodeURIComponent(GLOBAL_SCRIPTS_DIR))
                .then(response => response.json())
                .catch(() => ({ files: [] }))
        ]).then(([local, global]) => {
            lastFilePaths = local.files || [];
            lastGlobalFilePaths = global.files || [];
            renderCachedFileList();
        }).catch(err => console.error('Failed to load file list:', err));
    }

    function fillFileTree(container, filePaths, filter, opts) {
        if (!container) return;
        const readOnly = !!(opts && opts.readOnly);
        container.innerHTML = '';
        container.className = 'file-tree' + (readOnly ? ' readonly' : '');
        const treeRoot = buildFileTree(filePaths);
        const rendered = renderFileTree(treeRoot, container, filter, opts);
        if (rendered === 0) {
            const empty = document.createElement('div');
            empty.className = 'file-tree-empty';
            empty.textContent = filter ? '无匹配文件' : '暂无文件';
            container.appendChild(empty);
        }
    }

    function renderCachedFileList() {
        const filter = currentFilter.toLowerCase();
        fillFileTree(fileListContainer, lastFilePaths, filter, { readOnly: false });
        fillFileTree(globalFileList, lastGlobalFilePaths, filter, {
            readOnly: true,
            pathPrefix: GLOBAL_SCRIPTS_DIR
        });
        updateSelectionVisuals();
        updateDirtyVisuals();
    }

    function buildFileTree(filePaths) {
        const root = { name: '', path: '', type: 'folder', children: {} };
        filePaths.sort().forEach(path => {
            const isDir = path.endsWith('/');
            const cleanPath = isDir ? path.slice(0, -1) : path;
            if (!cleanPath) return;
            const parts = cleanPath.split('/');
            let current = root;
            parts.forEach((part, index) => {
                if (!current.children[part]) {
                    current.children[part] = {
                        name: part,
                        path: parts.slice(0, index + 1).join('/'),
                        type: 'folder',
                        children: {}
                    };
                }
                current = current.children[part];
            });
            if (isDir) {
                current.type = 'folder';
                if (!current.children) current.children = {};
            } else {
                current.type = 'file';
                delete current.children;
            }
        });
        return root;
    }

    function setFolderOpen(toggleEl, childrenEl, iconEl, path, expanded, persist) {
        toggleEl.classList.toggle('expanded', expanded);
        childrenEl.classList.toggle('expanded', expanded);
        if (iconEl) iconEl.textContent = fileIcon('', true, expanded);
        if (persist) {
            if (expanded) expandedPaths.add(path);
            else expandedPaths.delete(path);
            persistExpanded();
        }
    }

    function renderFileTree(node, container, filter, opts) {
        opts = opts || {};
        const readOnly = !!opts.readOnly;
        const children = node.children ? Object.values(node.children) : [];
        children.sort((a, b) => {
            if (a.type === b.type) return a.name.localeCompare(b.name, 'zh-CN');
            return a.type === 'folder' ? -1 : 1;
        });

        let rendered = 0;
        children.forEach(child => {
            const isFolder = child.type === 'folder';
            const visible = !filter || nodeMatches(child, filter) || (isFolder && folderHasMatch(child, filter));
            if (!visible) return;
            rendered += 1;
            const fullPath = opts.pathPrefix ? joinPath(opts.pathPrefix, child.path) : child.path;

            const nodeEl = document.createElement('div');
            nodeEl.className = 'tree-node';

            const contentEl = document.createElement('div');
            contentEl.className = 'tree-content' + (readOnly ? ' readonly' : '');
            contentEl.dataset.path = fullPath;
            contentEl.dataset.type = child.type;
            contentEl.title = readOnly ? (fullPath + '（只读）') : fullPath;
            contentEl.draggable = !readOnly;

            const toggleEl = document.createElement('span');
            toggleEl.className = isFolder ? 'tree-toggle' : 'tree-toggle empty';
            toggleEl.textContent = isFolder ? '▶' : '';

            const iconEl = document.createElement('span');
            iconEl.className = 'tree-icon';

            const labelEl = document.createElement('span');
            labelEl.className = 'tree-label';
            labelEl.textContent = child.name;

            contentEl.appendChild(toggleEl);
            contentEl.appendChild(iconEl);
            contentEl.appendChild(labelEl);

            const childrenEl = document.createElement('div');
            childrenEl.className = 'tree-children';
            nodeEl.appendChild(contentEl);
            nodeEl.appendChild(childrenEl);
            container.appendChild(nodeEl);

            const expandForFilter = !!(filter && isFolder && folderHasMatch(child, filter));
            const expanded = isFolder && (expandedPaths.has(fullPath) || expandForFilter);
            iconEl.textContent = fileIcon(child.name, isFolder, expanded);
            if (expanded) setFolderOpen(toggleEl, childrenEl, iconEl, fullPath, true, false);

            toggleEl.addEventListener('click', (e) => {
                e.preventDefault();
                e.stopPropagation();
                if (!isFolder) return;
                setFolderOpen(toggleEl, childrenEl, iconEl, fullPath, !childrenEl.classList.contains('expanded'), true);
            });

            contentEl.addEventListener('click', (e) => {
                e.stopPropagation();
                focusTree(contentEl);
                const multi = e.ctrlKey || e.metaKey;
                const range = e.shiftKey;
                handleSelection(fullPath, multi, range);
                if (!isFolder && !multi && !range) loadFile(fullPath);
            });

            contentEl.addEventListener('dblclick', (e) => {
                e.stopPropagation();
                if (isFolder) {
                    setFolderOpen(toggleEl, childrenEl, iconEl, fullPath, !childrenEl.classList.contains('expanded'), true);
                }
            });

            contentEl.addEventListener('contextmenu', (e) => {
                e.preventDefault();
                e.stopPropagation();
                focusTree(contentEl);
                if (!selectedPaths.has(fullPath)) handleSelection(fullPath, false, false);
                showContextMenu(e.clientX, e.clientY, fullPath, child.type);
            });

            if (!readOnly) {
                contentEl.addEventListener('dragstart', (e) => {
                    e.dataTransfer.setData('application/x-gcv5-path', fullPath);
                    e.dataTransfer.setData('text/plain', fullPath);
                    e.dataTransfer.effectAllowed = 'move';
                    contentEl.classList.add('dragging');
                });
                contentEl.addEventListener('dragend', () => {
                    contentEl.classList.remove('dragging');
                    allTreeContainers().forEach(tree => {
                        tree.querySelectorAll('.drop-target').forEach(el => el.classList.remove('drop-target'));
                    });
                    if (filePanel) filePanel.classList.remove('drop-target');
                });
                contentEl.addEventListener('dragover', (e) => {
                    e.preventDefault();
                    e.stopPropagation();
                    contentEl.classList.add('drop-target');
                });
                contentEl.addEventListener('dragleave', () => contentEl.classList.remove('drop-target'));
                contentEl.addEventListener('drop', (e) => {
                    e.preventDefault();
                    e.stopPropagation();
                    contentEl.classList.remove('drop-target');
                    const destFolder = isFolder ? fullPath : parentPath(fullPath);
                    handleExplorerDrop(e, destFolder, fullPath);
                });
            }

            if (isFolder && child.children) renderFileTree(child, childrenEl, filter, opts);
        });
        return rendered;
    }

    function handleSelection(path, multi, range) {
        if (range && lastClickedPath) {
            const visible = getVisibleContentEls().map(el => el.dataset.path);
            const i1 = visible.indexOf(lastClickedPath);
            const i2 = visible.indexOf(path);
            if (i1 >= 0 && i2 >= 0) {
                const from = Math.min(i1, i2);
                const to = Math.max(i1, i2);
                if (!multi) selectedPaths.clear();
                for (let i = from; i <= to; i++) selectedPaths.add(visible[i]);
                updateSelectionVisuals();
                return;
            }
        }
        if (!multi) selectedPaths.clear();
        if (selectedPaths.has(path) && multi) selectedPaths.delete(path);
        else selectedPaths.add(path);
        lastClickedPath = path;
        updateSelectionVisuals();
    }

    function updateSelectionVisuals() {
        allTreeContainers().forEach((tree) => {
            tree.querySelectorAll('.tree-content').forEach(el => {
                const p = el.dataset.path;
                el.classList.toggle('selected', selectedPaths.has(p));
                el.classList.toggle('active', p === currentFile);
            });
        });
    }

    function showContextMenu(x, y, path, type) {
        if (!contextMenu) return;
        const readOnly = isGlobalPath(path) || type === 'global-root';
        if (readOnly && type !== 'file') return;
        contextMenu.style.left = `${x}px`;
        contextMenu.style.top = `${y}px`;
        contextMenu.style.display = 'block';
        contextMenu.dataset.path = path;
        contextMenu.dataset.type = type;
        const isRoot = path === '' || type === 'root';
        contextMenu.querySelectorAll('[data-write]').forEach((el) => {
            el.style.display = readOnly ? 'none' : '';
        });
        const renameBtn = contextMenu.querySelector('[data-action="rename"]');
        const downloadBtn = contextMenu.querySelector('[data-action="download"]');
        const deleteBtn = contextMenu.querySelector('[data-action="delete"]');
        const copyBtn = contextMenu.querySelector('[data-action="copy"]');
        const cutBtn = contextMenu.querySelector('[data-action="cut"]');
        const pasteBtn = contextMenu.querySelector('[data-action="paste"]');
        const dupBtn = contextMenu.querySelector('[data-action="duplicate"]');
        const toLocalBtn = contextMenu.querySelector('[data-action="copy-to-local"]');
        if (renameBtn && !readOnly) renameBtn.style.display = isRoot ? 'none' : 'block';
        if (downloadBtn) downloadBtn.style.display = type === 'file' ? 'block' : 'none';
        if (copyBtn) copyBtn.style.display = isRoot ? 'none' : 'block';
        if (cutBtn && !readOnly) cutBtn.style.display = isRoot ? 'none' : 'block';
        if (pasteBtn && !readOnly) {
            pasteBtn.style.display = explorerClipboard.paths.length ? 'block' : 'none';
        }
        if (dupBtn && !readOnly) dupBtn.style.display = isRoot ? 'none' : 'block';
        if (toLocalBtn) toLocalBtn.style.display = (readOnly && type === 'file') ? 'block' : 'none';
        if (deleteBtn && !readOnly) {
            deleteBtn.style.display = isRoot ? 'none' : 'block';
            if (!isRoot) deleteBtn.textContent = `删除 (${Math.max(selectedPaths.size, 1)})`;
        }
    }

    if (contextMenu) {
        contextMenu.addEventListener('click', (e) => {
            const action = e.target.getAttribute('data-action');
            if (!action) return;
            const targetPath = contextMenu.dataset.path || '';
            const targetType = contextMenu.dataset.type;
            if (isGlobalPath(targetPath) && action !== 'download' && action !== 'copy' && action !== 'copy-to-local') return;
            const parentFolder = (targetType === 'folder' || targetType === 'root')
                ? targetPath
                : parentPath(targetPath);

            if (action === 'new-file') {
                const name = prompt('请输入文件名:', 'new_file.lua');
                if (name) createFile(joinPath(parentFolder, name));
            } else if (action === 'new-folder') {
                const name = prompt('请输入文件夹名:', 'new_folder');
                if (name) createFolder(joinPath(parentFolder, name));
            } else if (action === 'rename' && targetPath) {
                startInlineRename(targetPath);
            } else if (action === 'upload') {
                pendingUploadDest = parentFolder;
                if (fileUploadInput) fileUploadInput.click();
            } else if (action === 'copy' && targetPath) {
                setExplorerClipboard('copy', selectedOr([targetPath]));
            } else if (action === 'cut' && targetPath) {
                setExplorerClipboard('cut', selectedOr([targetPath]).filter(p => !isGlobalPath(p)));
            } else if (action === 'paste') {
                pasteClipboard(parentFolder);
            } else if (action === 'duplicate' && targetPath) {
                duplicatePaths(selectedOr([targetPath]).filter(p => !isGlobalPath(p)));
            } else if (action === 'copy-to-local' && targetPath) {
                copyPathsToLocal(selectedOr([targetPath]).filter(isGlobalPath));
            } else if (action === 'download' && targetType === 'file') {
                downloadFile(targetPath);
            } else if (action === 'delete') {
                const pathsToDelete = (selectedPaths.size > 0 ? Array.from(selectedPaths) : [targetPath])
                    .filter(p => p && !isGlobalPath(p));
                if (!pathsToDelete.length) return;
                if (confirm(`确定要删除选中的 ${pathsToDelete.length} 个项目吗?`)) deleteFiles(pathsToDelete);
            }
            contextMenu.style.display = 'none';
        });
    }

    function bindTreeEvents(treeEl, opts) {
        if (!treeEl) return;
        const readOnly = !!(opts && opts.readOnly);
        treeEl.addEventListener('click', (e) => {
            if (e.target === treeEl) {
                treeEl.focus({ preventScroll: true });
                selectedPaths.clear();
                lastClickedPath = null;
                updateSelectionVisuals();
            }
        });
        treeEl.addEventListener('contextmenu', (e) => {
            if (e.target === treeEl) {
                e.preventDefault();
                selectedPaths.clear();
                lastClickedPath = null;
                updateSelectionVisuals();
                if (!readOnly) showContextMenu(e.clientX, e.clientY, '', 'root');
            }
        });
        if (readOnly) {
            treeEl.addEventListener('dragover', (e) => {
                e.preventDefault();
                e.stopPropagation();
                if (e.dataTransfer) e.dataTransfer.dropEffect = 'none';
            });
            treeEl.addEventListener('drop', (e) => {
                e.preventDefault();
                e.stopPropagation();
            });
        } else {
            treeEl.addEventListener('dragover', (e) => {
                e.preventDefault();
                e.stopPropagation();
                if (filePanel) filePanel.classList.add('drop-target');
            });
            treeEl.addEventListener('dragleave', (e) => {
                if (e.target === treeEl && filePanel) filePanel.classList.remove('drop-target');
            });
            treeEl.addEventListener('drop', (e) => {
                e.preventDefault();
                e.stopPropagation();
                if (filePanel) filePanel.classList.remove('drop-target');
                handleExplorerDrop(e, '', '');
            });
        }
        treeEl.addEventListener('keydown', (e) => {
            if (e.target && e.target.classList.contains('tree-rename-input')) return;
            handleTreeKeydown(e);
        });
    }

    bindTreeEvents(fileListContainer, { readOnly: false });
    bindTreeEvents(globalFileList, { readOnly: true });

    if (filePanel) {
        filePanel.addEventListener('dragover', (e) => {
            if (isOverGlobalExplorer(e.target)) {
                e.preventDefault();
                if (e.dataTransfer) e.dataTransfer.dropEffect = 'none';
                filePanel.classList.remove('drop-target');
                return;
            }
            e.preventDefault();
            filePanel.classList.add('drop-target');
        });
        filePanel.addEventListener('dragleave', (e) => {
            if (e.target === filePanel) filePanel.classList.remove('drop-target');
        });
        filePanel.addEventListener('drop', (e) => {
            e.preventDefault();
            filePanel.classList.remove('drop-target');
            if (isOverGlobalExplorer(e.target)) return;
            if (fileListContainer && fileListContainer.contains(e.target)) return;
            const dest = selectedFolderPath();
            if (isGlobalPath(dest)) return;
            handleExplorerDrop(e, dest, '');
        });
    }

    function handleTreeKeydown(e) {
        const visible = getVisibleContentEls();
        if (!visible.length && e.key !== 'Escape') return;
        const currentPath = lastClickedPath || currentFile || (visible[0] && visible[0].dataset.path);
        const idx = visible.findIndex(el => el.dataset.path === currentPath);

        if (e.key === 'ArrowDown' || e.key === 'ArrowUp') {
            e.preventDefault();
            const next = e.key === 'ArrowDown'
                ? visible[Math.min(idx + 1, visible.length - 1)]
                : visible[Math.max(idx - 1, 0)];
            if (!next) return;
            handleSelection(next.dataset.path, e.ctrlKey || e.metaKey, e.shiftKey);
            next.scrollIntoView({ block: 'nearest' });
        } else if (e.key === 'ArrowRight') {
            e.preventDefault();
            const el = visible[idx];
            if (!el || el.dataset.type !== 'folder') return;
            const childrenEl = el.nextElementSibling;
            const toggleEl = el.querySelector('.tree-toggle');
            const iconEl = el.querySelector('.tree-icon');
            if (childrenEl && !childrenEl.classList.contains('expanded')) {
                setFolderOpen(toggleEl, childrenEl, iconEl, el.dataset.path, true, true);
            } else {
                const child = visible[idx + 1];
                if (child && child.dataset.path.startsWith(el.dataset.path + '/')) {
                    handleSelection(child.dataset.path, false, false);
                    child.scrollIntoView({ block: 'nearest' });
                }
            }
        } else if (e.key === 'ArrowLeft') {
            e.preventDefault();
            const el = visible[idx];
            if (!el) return;
            const childrenEl = el.nextElementSibling;
            const toggleEl = el.querySelector('.tree-toggle');
            const iconEl = el.querySelector('.tree-icon');
            if (el.dataset.type === 'folder' && childrenEl && childrenEl.classList.contains('expanded')) {
                setFolderOpen(toggleEl, childrenEl, iconEl, el.dataset.path, false, true);
            } else {
                const parent = parentPath(el.dataset.path);
                if (parent) {
                    handleSelection(parent, false, false);
                    const parentEl = findContentEl(parent);
                    if (parentEl) parentEl.scrollIntoView({ block: 'nearest' });
                }
            }
        } else if (e.key === 'Enter') {
            e.preventDefault();
            const el = visible[idx];
            if (!el) return;
            if (el.dataset.type === 'folder') {
                const childrenEl = el.nextElementSibling;
                const toggleEl = el.querySelector('.tree-toggle');
                const iconEl = el.querySelector('.tree-icon');
                setFolderOpen(toggleEl, childrenEl, iconEl, el.dataset.path, !childrenEl.classList.contains('expanded'), true);
            } else {
                handleSelection(el.dataset.path, false, false);
                loadFile(el.dataset.path);
            }
        } else if (e.key === 'F2') {
            e.preventDefault();
            const path = lastClickedPath || [...selectedPaths][0];
            if (!path || isGlobalPath(path)) return;
            startInlineRename(path);
        } else if (e.key === 'Delete' || e.key === 'Backspace') {
            const pathsToDelete = Array.from(selectedPaths).filter(p => p && !isGlobalPath(p));
            if (!pathsToDelete.length) return;
            e.preventDefault();
            if (confirm(`确定要删除选中的 ${pathsToDelete.length} 个项目吗?`)) deleteFiles(pathsToDelete);
        } else if (e.key === 'Escape') {
            selectedPaths.clear();
            lastClickedPath = null;
            updateSelectionVisuals();
        } else if ((e.ctrlKey || e.metaKey) && (e.key === 'c' || e.key === 'C') && !e.shiftKey) {
            e.preventDefault();
            setExplorerClipboard('copy', Array.from(selectedPaths));
        } else if ((e.ctrlKey || e.metaKey) && (e.key === 'x' || e.key === 'X')) {
            const paths = Array.from(selectedPaths).filter(p => p && !isGlobalPath(p));
            if (!paths.length) return;
            e.preventDefault();
            setExplorerClipboard('cut', paths);
        } else if ((e.ctrlKey || e.metaKey) && (e.key === 'v' || e.key === 'V')) {
            e.preventDefault();
            pasteClipboard(selectedFolderPath());
        } else if ((e.ctrlKey || e.metaKey) && (e.key === 'd' || e.key === 'D')) {
            const paths = Array.from(selectedPaths).filter(p => p && !isGlobalPath(p));
            if (!paths.length) return;
            e.preventDefault();
            duplicatePaths(paths);
        } else if ((e.ctrlKey || e.metaKey) && (e.key === 'a' || e.key === 'A')) {
            e.preventDefault();
            selectedPaths = new Set(visible.map(el => el.dataset.path));
            updateSelectionVisuals();
        }
    }

    function startInlineRename(path) {
        if (!path || isGlobalPath(path)) return;
        const contentEl = findContentEl(path);
        if (!contentEl) return;
        const label = contentEl.querySelector('.tree-label');
        if (!label) return;
        const oldName = label.textContent;
        const input = document.createElement('input');
        input.className = 'tree-rename-input';
        input.value = oldName;
        input.draggable = false;
        label.replaceWith(input);
        input.focus();
        input.select();
        let finished = false;
        const finish = (commit) => {
            if (finished) return;
            finished = true;
            const newName = input.value.trim();
            if (commit && newName && newName !== oldName && !newName.includes('/') && !newName.includes('\\')) {
                renamePath(path, joinPath(parentPath(path), newName));
            } else {
                renderCachedFileList();
            }
        };
        input.addEventListener('keydown', (e) => {
            e.stopPropagation();
            if (e.key === 'Enter') {
                e.preventDefault();
                finish(true);
            } else if (e.key === 'Escape') {
                e.preventDefault();
                finish(false);
            }
        });
        input.addEventListener('blur', () => finish(true));
    }

    function renamePath(src, dst) {
        if (!src || !dst || src === dst) return;
        fetch('/files/rename', {
            method: 'POST',
            headers: { 'Content-Type': 'application/json' },
            body: JSON.stringify({ src, dst })
        })
            .then(r => r.json())
            .then(data => {
                if (!data.success) {
                    alert('重命名失败: ' + (data.error || '未知错误'));
                    renderCachedFileList();
                    return;
                }
                if (currentFile) currentFile = remapPathPrefix(src, dst, currentFile);
                const nextExpanded = new Set();
                expandedPaths.forEach(p => nextExpanded.add(remapPathPrefix(src, dst, p)));
                expandedPaths = nextExpanded;
                persistExpanded();
                const nextSelected = new Set();
                selectedPaths.forEach(p => nextSelected.add(remapPathPrefix(src, dst, p)));
                selectedPaths = nextSelected;
                lastClickedPath = remapPathPrefix(src, dst, lastClickedPath);
                if (tabSession) tabSession.remapPath(src, dst);
                expandAncestors(dst);
                loadFileList();
            })
            .catch(err => alert('重命名失败: ' + err));
    }

    function handleExplorerDrop(e, destFolder, dropPath) {
        if (isGlobalPath(destFolder) || isGlobalPath(dropPath)) return;
        const files = e.dataTransfer && e.dataTransfer.files;
        if (files && files.length) {
            uploadFiles(files, destFolder);
            return;
        }
        const src = (e.dataTransfer.getData('application/x-gcv5-path') || e.dataTransfer.getData('text/plain') || '').trim();
        if (!src || isGlobalPath(src)) return;
        if (dropPath && (src === dropPath || dropPath.startsWith(src + '/'))) return;
        const dst = joinPath(destFolder, baseName(src));
        if (dst === src || dst.startsWith(src + '/')) return;
        renamePath(src, dst);
    }

    function selectedOr(fallback) {
        const sel = Array.from(selectedPaths).filter(Boolean);
        return sel.length ? sel : (fallback || []);
    }

    function setExplorerClipboard(mode, paths) {
        explorerClipboard = { mode: mode || 'copy', paths: (paths || []).filter(Boolean) };
    }

    function localOccupied(rel) {
        const n = String(rel || '').replace(/\/$/, '');
        return lastFilePaths.some((p) => String(p).replace(/\/$/, '') === n);
    }

    function uniqueLocalDest(folder, name) {
        const i = String(name).lastIndexOf('.');
        const stem = i > 0 ? name.slice(0, i) : name;
        const ext = i > 0 ? name.slice(i) : '';
        let dest = joinPath(folder, name);
        if (!localOccupied(dest)) return dest;
        dest = joinPath(folder, stem + ' copy' + ext);
        let n = 2;
        while (localOccupied(dest)) {
            dest = joinPath(folder, stem + ' copy ' + n + ext);
            n += 1;
        }
        return dest;
    }

    function copyFileRequest(src, dst) {
        return fetch('/files/copy', {
            method: 'POST',
            headers: { 'Content-Type': 'application/json' },
            body: JSON.stringify({ src: src, dst: dst })
        }).then((r) => r.json()).then((data) => {
            if (!data.success) throw new Error(data.error || '复制失败');
            lastFilePaths.push(dst);
            return data;
        });
    }

    function pasteClipboard(destFolder) {
        const clip = explorerClipboard;
        if (!clip.paths.length) return;
        destFolder = destFolder || '';
        if (isGlobalPath(destFolder)) return;
        const jobs = clip.paths.map((src) => {
            if (clip.mode === 'cut' && !isGlobalPath(src)) {
                let dest = joinPath(destFolder, baseName(src));
                if (dest === src) return Promise.resolve();
                if (localOccupied(dest)) dest = uniqueLocalDest(destFolder, baseName(src));
                return fetch('/files/rename', {
                    method: 'POST',
                    headers: { 'Content-Type': 'application/json' },
                    body: JSON.stringify({ src: src, dst: dest })
                }).then((r) => r.json()).then((data) => {
                    if (!data.success) throw new Error(data.error || '移动失败');
                    if (tabSession) tabSession.remapPath(src, dest);
                });
            }
            return copyFileRequest(src, uniqueLocalDest(destFolder, baseName(src)));
        });
        Promise.all(jobs)
            .then(() => {
                if (clip.mode === 'cut') explorerClipboard = { mode: 'copy', paths: [] };
                if (destFolder) expandAncestors(joinPath(destFolder, 'x'));
                loadFileList();
            })
            .catch((err) => alert(String(err.message || err)));
    }

    function duplicatePaths(paths) {
        Promise.all((paths || []).map((src) => (
            copyFileRequest(src, uniqueLocalDest(parentPath(src), baseName(src)))
        )))
            .then(() => loadFileList())
            .catch((err) => alert(String(err.message || err)));
    }

    function copyPathsToLocal(paths) {
        Promise.all((paths || []).map((src) => (
            copyFileRequest(src, uniqueLocalDest('', baseName(src)))
        )))
            .then(() => loadFileList())
            .catch((err) => alert(String(err.message || err)));
    }

    function downloadFile(path) {
        fetch(encodeFileUrl(path) + '/download')
            .then(res => {
                if (!res.ok) return res.json().then(d => Promise.reject(d.error || res.statusText));
                return res.blob();
            })
            .then(blob => {
                const url = URL.createObjectURL(blob);
                const a = document.createElement('a');
                a.href = url;
                a.download = baseName(path);
                document.body.appendChild(a);
                a.click();
                a.remove();
                URL.revokeObjectURL(url);
            })
            .catch(err => alert('下载失败: ' + err));
    }

    function uploadFiles(fileList, dest) {
        if (isGlobalPath(dest)) return;
        const files = Array.from(fileList || []);
        if (!files.length) return;
        const formData = new FormData();
        files.forEach(f => formData.append('file', f));
        if (dest) formData.append('dest', dest);
        fetch('/files/upload', { method: 'POST', body: formData })
            .then(r => r.json())
            .then(data => {
                if (data.success) {
                    if (dest) expandAncestors(joinPath(dest, 'x'));
                    loadFileList();
                } else alert('上传文件失败: ' + (data.error || '未知错误'));
            })
            .catch(err => alert('上传文件失败: ' + err));
    }

    function revealEditorLine(line1, ch) {
        if (!editor || line1 == null || !editor.setCursor) return;
        const line = Math.max(0, Number(line1) - 1);
        const col = Math.max(0, Number(ch) || 0);
        editor.setCursor({ line: line, ch: col });
        if (editor.scrollIntoView) editor.scrollIntoView({ line: line, ch: col }, 80);
        if (editor.focus) editor.focus();
    }

    function loadFile(filename, opts) {
        opts = opts || {};
        const after = () => revealEditorLine(opts.line, opts.ch);
        if (tabSession && tabSession.findTab(filename)) {
            tabSession.activate(filename);
            after();
            return Promise.resolve();
        }
        return fetch(encodeFileUrl(filename))
            .then(res => res.json())
            .then(data => {
                if (data.content !== undefined) {
                    if (tabSession) {
                        tabSession.open(filename, data.content, { readOnly: isGlobalPath(filename) });
                    } else {
                        suppressDirty = true;
                        editor.setValue(data.content);
                        suppressDirty = false;
                        if (editor && editor.setOption) editor.setOption('readOnly', isGlobalPath(filename));
                        currentFile = filename;
                        markClean(data.content);
                        onEditorTabActive({ path: filename, content: data.content, readOnly: isGlobalPath(filename) });
                    }
                    after();
                } else alert('打开文件失败: ' + (data.error || '未知错误'));
            })
            .catch(err => alert('打开文件失败: ' + err));
    }

    function onFormatResult(result) {
        if (!result || result.reason === 'readonly') return;
        if (!fgLogManager) return;
        if (result.reason === 'json') {
            const msg = result.error && result.error.message ? result.error.message : '无法解析';
            fgLogManager.addLog('JSON 格式化失败: ' + msg, 'error');
            return;
        }
        if (result.reason === 'unsupported') {
            fgLogManager.addLog('当前文件类型不支持格式化', 'info');
            return;
        }
        if (result.reason === 'no-formatter') {
            fgLogManager.addLog('Lua 格式化组件未加载', 'error');
            return;
        }
        if (result.ok && result.changed) fgLogManager.addLog('已格式化', 'info');
    }

    function formatCurrentFile() {
        if (isGlobalPath(currentFile)) {
            if (fgLogManager) fgLogManager.addLog('全局库文件只读，无法格式化', 'info');
            return;
        }
        if (!window.GCV5Editor || !editor) return;
        GCV5Editor.formatDocument(editor, { onResult: onFormatResult });
    }

    function saveFile() {
        if (tabSession) tabSession.flushActive();
        if (isGlobalPath(currentFile)) {
            if (fgLogManager) fgLogManager.addLog('全局库文件只读，无法保存', 'info');
            return;
        }
        if (!currentFile) {
            const name = prompt('请输入文件名 (例如: test.lua):', 'new_script.lua');
            if (!name) return;
            currentFile = name.endsWith('.lua') ? name : name + '.lua';
            if (tabSession && !tabSession.findTab(currentFile)) {
                tabSession.open(currentFile, editor.getValue(), { savedContent: '', isDirty: true });
            }
        }
        const content = editor.getValue();
        fetch(encodeFileUrl(currentFile), {
            method: 'POST',
            headers: { 'Content-Type': 'application/json' },
            body: JSON.stringify({ content })
        })
            .then(r => r.json())
            .then(d => {
                if (d.success) {
                    markClean(content);
                    fgLogManager.addLog(`文件已保存: ${currentFile}`, 'info');
                    expandAncestors(currentFile);
                    loadFileList();
                } else alert('保存失败: ' + d.error);
            });
    }

    function createFile(path) {
        if (!path || isGlobalPath(path)) return;
        fetch(encodeFileUrl(path), {
            method: 'POST',
            headers: { 'Content-Type': 'application/json' },
            body: JSON.stringify({ content: '-- New Lua File\n' })
        })
            .then(res => res.json())
            .then(data => {
                if (data.success) {
                    expandAncestors(path);
                    loadFileList();
                    loadFile(path);
                } else alert('创建文件失败: ' + data.error);
            });
    }

    function createFolder(path) {
        if (!path || isGlobalPath(path)) return;
        fetch('/files/folder', {
            method: 'POST',
            headers: { 'Content-Type': 'application/json' },
            body: JSON.stringify({ path: path })
        })
            .then(res => res.json())
            .then(data => {
                if (data.success) {
                    expandedPaths.add(path);
                    expandAncestors(path);
                    persistExpanded();
                    loadFileList();
                } else alert('创建文件夹失败: ' + data.error);
            });
    }

    function deleteFiles(paths) {
        fetch('/files/delete', {
            method: 'POST',
            headers: { 'Content-Type': 'application/json' },
            body: JSON.stringify({ filenames: paths })
        })
            .then(res => res.json())
            .then(data => {
                if (data.results) {
                    const failed = data.results.filter(r => !r.success);
                    if (failed.length > 0) {
                        alert('部分文件删除失败:\n' + failed.map(f => `${f.name}: ${f.error}`).join('\n'));
                    }
                    const deleted = new Set(paths);
                    if (tabSession) {
                        tabSession.closeMatching(tab => [...deleted].some(p => tab.path === p || tab.path.startsWith(p + '/')));
                    } else if (currentFile && [...deleted].some(p => currentFile === p || currentFile.startsWith(p + '/'))) {
                        currentFile = null;
                        suppressDirty = true;
                        editor.setValue('');
                        suppressDirty = false;
                        markClean('');
                    }
                    selectedPaths.clear();
                    lastClickedPath = null;
                    loadFileList();
                } else alert('删除失败: ' + (data.error || '未知错误'));
            });
    }

    const saveFileBtn = document.getElementById('save-file-btn');
    if (saveFileBtn) saveFileBtn.onclick = saveFile;
    const formatFileBtn = document.getElementById('format-file-btn');
    if (formatFileBtn) formatFileBtn.onclick = formatCurrentFile;

    const newFileBtn = document.getElementById('new-file-btn');
    const newFolderBtn = document.getElementById('new-folder-btn');
    const refreshFilesBtn = document.getElementById('refresh-files-btn');
    if (newFileBtn) {
        newFileBtn.onclick = () => {
            const folder = selectedFolderPath();
            const name = prompt('请输入文件名:', 'new_file.lua');
            if (name) createFile(joinPath(folder, name));
        };
    }
    if (newFolderBtn) {
        newFolderBtn.onclick = () => {
            const folder = selectedFolderPath();
            const name = prompt('请输入文件夹名:', 'new_folder');
            if (name) createFolder(joinPath(folder, name));
        };
    }
    if (refreshFilesBtn) refreshFilesBtn.onclick = loadFileList;
    if (fileFilterInput) {
        fileFilterInput.addEventListener('input', () => {
            currentFilter = fileFilterInput.value.trim();
            renderCachedFileList();
        });
    }
    if (fileUploadBtn) {
        fileUploadBtn.onclick = () => {
            pendingUploadDest = selectedFolderPath();
            if (fileUploadInput) fileUploadInput.click();
        };
    }
    if (fileUploadInput) {
        fileUploadInput.onchange = () => {
            const dest = pendingUploadDest;
            pendingUploadDest = '';
            uploadFiles(fileUploadInput.files, dest);
            fileUploadInput.value = '';
        };
    }

    document.addEventListener('keydown', (e) => {
        if (!(e.ctrlKey || e.metaKey) || (e.key !== 's' && e.key !== 'S')) return;
        const ae = document.activeElement;
        if (ae && ae.classList.contains('tree-rename-input')) return;
        e.preventDefault();
        saveFile();
    });

    // --- 7. Power & Meter Logic ---
    const powerSectionEl = document.querySelector('.power-section');

    function syncPowerCardState(selectEl) {
        const card = selectEl && selectEl.closest('.power-card');
        if (!card) return;
        card.classList.toggle('is-on', selectEl.value === '1');
    }

    function syncAllPowerCardStates() {
        document.querySelectorAll('.power-en').forEach(syncPowerCardState);
    }

    if (powerSectionEl) {
        powerSectionEl.onclick = (e) => {
            const btn = e.target.closest('button');
            if (!btn) return;
            if (btn.id === 'power-read-all') requestPowerAllAndRender();
            else {
                const name = btn.dataset.power;
                const metric = btn.dataset.metric;
                if (!name || !metric) return;
                setPowerOutput(name, metric, '...', null);
                fetch('/power/read', {
                    method: 'POST',
                    headers: { 'Content-Type': 'application/json' },
                    body: JSON.stringify({ name, metric })
                }).then(r => r.json()).then(d => setPowerOutput(name, metric, d.value, d.error));
            }
        };
        powerSectionEl.addEventListener('change', (e) => {
            if (e.target && e.target.classList.contains('power-en')) {
                syncPowerCardState(e.target);
            }
        });
        syncAllPowerCardStates();
    }

    function setPowerOutput(name, metric, value, error) {
        const outEl = document.getElementById(`power-${name}-${metric}-out`);
        if (!outEl) return;
        if (error) outEl.value = '错误';
        else outEl.value = value;
    }

    function requestPowerAllAndRender() {
        fetch('/power/read_all', { method: 'POST' })
            .then(r => r.json())
            .then(d => {
                ["VCC", "IOVCC", "VSP", "VSN", "AVDD", "VDD", "ELVDD", "ELVSS"].forEach(name => {
                    const item = d.data && d.data[name] ? d.data[name] : {};
                    setPowerOutput(name, 'voltage', item.voltage, item.voltage === undefined);
                    setPowerOutput(name, 'current', item.current, item.current === undefined);
                });
            });
    }

    const zeroCurrentButton = document.getElementById('power-zero-current');
    if (zeroCurrentButton) zeroCurrentButton.onclick = async () => {
        const result = document.getElementById('power-zero-result');
        zeroCurrentButton.disabled = true;
        result.textContent = '校零中…';
        try {
            const response = await fetch('/power/zero_current', {method: 'POST'});
            const data = await response.json();
            if (!response.ok || !data.success) throw new Error(data.error || '校零失败，请检查电源板固件和采样状态');
            result.textContent = '已临时校零（重启恢复）';
            requestPowerAllAndRender();
        } catch (error) {
            result.textContent = error.message;
        } finally {
            zeroCurrentButton.disabled = false;
        }
    };

    // --- 8. Hardware Metrics & Config Sync ---
    let saveTimeout = null;
    function debouncedSave() {
        if (saveTimeout) clearTimeout(saveTimeout);
        saveTimeout = setTimeout(() => {
            console.log('Debounced saving config...');
            saveConfigLua();
        }, 500); // 500ms debounce
    }

    function bindConfigEvents() {
        const configInputs = document.querySelectorAll('[data-config]');
        console.log(`Found ${configInputs.length} config inputs to bind.`);
        configInputs.forEach(input => {
            input.onchange = () => {
                updateMetrics();
                saveConfigLua(); // Immediate on blur or select change
            };
            input.oninput = () => {
                updateMetrics();
                debouncedSave(); // Debounced as they type
            };
        });
    }

    function updateMetrics() {
        const clk = parseNumber(document.getElementById('pixel-clock').value) * 1000;
        const lanes = parseNumber(document.getElementById('mipi-lane').value);
        const fmt = parseNumber(document.getElementById('pixel-format').value);
        const hTotal = parseNumber(document.getElementById('h-adr').value) + parseNumber(document.getElementById('h-fp').value) + parseNumber(document.getElementById('h-bp').value) + parseNumber(document.getElementById('h-sync').value);
        const vTotal = parseNumber(document.getElementById('v-adr').value) + parseNumber(document.getElementById('v-fp').value) + parseNumber(document.getElementById('v-bp').value) + parseNumber(document.getElementById('v-sync').value);

        if (hTotal > 0 && vTotal > 0) {
            const fpsEl = document.getElementById('calc-fps');
            if (fpsEl) fpsEl.textContent = `${(clk / (hTotal * vTotal)).toFixed(2)} Hz`;
        }
        if (lanes > 0) {
            let bpp = (fmt === 1 || fmt === 2) ? 18 : (fmt === 3 ? 16 : 24);
            const speedMbps = (clk * bpp) / lanes / 1e6;
            const speedEl = document.getElementById('calc-speed');
            if (speedEl) speedEl.textContent = `${speedMbps.toFixed(2)} Mbps (${(speedMbps / 1000).toFixed(2)} Gbps)`;
        }
    }

    function buildConfigLua() {
        const getVal = id => document.getElementById(id).value;
        const parseNum = id => parseNumber(getVal(id));

        const clk = parseNum('pixel-clock');
        const hActive = parseNum('h-adr');
        const vActive = parseNum('v-adr');
        const hSync = parseNum('h-sync');
        const hBp = parseNum('h-bp');
        const hFp = parseNum('h-fp');
        const vSync = parseNum('v-sync');
        const vBp = parseNum('v-bp');
        const vFp = parseNum('v-fp');
        const pixelFormat = parseNum('pixel-format');
        const lanes = parseNum('mipi-lane');
        const protocol = getVal('mipi-protocol');
        const flags = 0;

        const powerNames = ["VCC", "IOVCC", "VSP", "VSN", "AVDD", "VDD", "ELVDD", "ELVSS"];
        const powerConfigLines = powerNames.map(n => {
            const en = document.getElementById(`power-${n}-en`).value;
            const volt = document.getElementById(`power-${n}-voltage`).value;
            const limit = document.getElementById(`power-${n}-limit`).value;
            return `${n}_EN = ${en || 0}\n${n}_VOLT = ${volt || 0}\n${n}_CURR_LIMIT = ${limit || 0}`;
        }).join('\n');

        const imageLines = [];
        if (currentImageList && currentImageList.length > 0) {
            imageLines.push('images = {');
            currentImageList.forEach(img => {
                const name = typeof img === 'object' ? (img.path || img.name) : img;
                imageLines.push(`    "${name}",`);
            });
            imageLines.push('}');
        } else {
            imageLines.push('images = {}');
        }

        return [
            'dsi = HalMipiDsiControl()',
            'dsi.open_device()',
            '',
            '-- Hardware Configuration',
            `clk = ${clk}`,
            `h_active = ${hActive}`,
            `v_active = ${vActive}`,
            `h_sync = ${hSync}`,
            `h_bp = ${hBp}`,
            `h_fp = ${hFp}`,
            `v_sync = ${vSync}`,
            `v_bp = ${vBp}`,
            `v_fp = ${vFp}`,
            `flags = ${flags}`,
            `pixel_format = ${Number.isFinite(pixelFormat) ? pixelFormat : 0}`,
            `lanes = ${lanes}`,
            `mipi_protocol = "${protocol}"`,
            '',
            '-- Image List',
            ...imageLines,
            '',
            '-- Power Configuration',
            powerConfigLines,
            '',
            'local current_image_num = 1',
            'function loop_image()',
            '    drm.show_image(images[current_image_num])',
            '    current_image_num = current_image_num + 1',
            '    if current_image_num > #images then',
            '        current_image_num = 1',
            '    end',
            'end',
            '',
            'function config_timing()',
            `    print("config", clk, h_active, v_active, h_sync, h_bp, h_fp, v_sync, v_bp, v_fp, flags, pixel_format, lanes)`,
            '    timing = DisplayTiming(clk, h_active, v_active, h_sync, h_bp, h_fp, v_sync, v_bp, v_fp, flags, pixel_format, lanes)',
            '    dsi.set_timing(timing)',
            '    dsi.enter_lp11()',
            'end',
            '',
            'function config_power_value()',
            '    power:set_voltage("VCC", VCC_VOLT or 0);        power:set_current_limit("VCC", VCC_CURR_LIMIT or 0)',
            '    power:set_voltage("IOVCC", IOVCC_VOLT or 0);    power:set_current_limit("IOVCC", IOVCC_CURR_LIMIT or 0)',
            '    power:set_voltage("VSP", VSP_VOLT or 0);        power:set_current_limit("VSP", VSP_CURR_LIMIT or 0)',
            '    power:set_voltage("VSN", VSN_VOLT or 0);        power:set_current_limit("VSN", VSN_CURR_LIMIT or 0)',
            '    power:set_voltage("AVDD", AVDD_VOLT or 0);      power:set_current_limit("AVDD", AVDD_CURR_LIMIT or 0)',
            '    power:set_voltage("VDD", VDD_VOLT or 0);        power:set_current_limit("VDD", VDD_CURR_LIMIT or 0)',
            '    power:set_voltage("ELVDD", ELVDD_VOLT or 0);    power:set_current_limit("ELVDD", ELVDD_CURR_LIMIT or 0)',
            '    power:set_voltage("ELVSS", ELVSS_VOLT or 0);    power:set_current_limit("ELVSS", ELVSS_CURR_LIMIT or 0)',
            'end',
            '',
            '--[[',
            'function config_power_en()',
            '    power:set_power_en("VCC", VCC_EN or 0)         ',
            '    delay(10)                                      ',
            '    power:set_power_en("IOVCC", IOVCC_EN or 0)     ',
            '    delay(10)                                      ',
            '    power:set_power_en("VSP", VSP_EN or 0)         ',
            '    delay(10)                                      ',
            '    power:set_power_en("VSN", VSN_EN or 0)         ',
            '    delay(10)                                      ',
            '    power:set_power_en("AVDD", AVDD_EN or 0)       ',
            '    delay(10)                                      ',
            '    power:set_power_en("VDD", VDD_EN or 0)         ',
            '    delay(10)                                      ',
            '    power:set_power_en("ELVDD", ELVDD_EN or 0)     ',
            '    delay(10)                                      ',
            '    power:set_power_en("ELVSS", ELVSS_EN or 0)     ',
            '    delay(10)                                      ',
            'end',
            '--]]',
        ].join('\n');
    }


    function saveConfigLua() {
        const content = buildConfigLua();
        const configPath = 'init_code/config.lua';

        if (tabSession && tabSession.findTab(configPath)) {
            tabSession.updateStored(configPath, content, true);
        } else if (currentFile === configPath && editor) {
            const cursor = editor.getCursor ? editor.getCursor() : null;
            const scroll = editor.getScrollInfo ? editor.getScrollInfo() : null;

            suppressDirty = true;
            editor.setValue(content);
            suppressDirty = false;
            markClean(content);

            if (cursor) editor.setCursor(cursor);
            if (scroll) editor.scrollTo(scroll.left, scroll.top);
        }

        fetch('/files/init_code/config.lua', {
            method: 'POST',
            headers: { 'Content-Type': 'application/json' },
            body: JSON.stringify({ content })
        });
    }

    function populateInputsFromConfig(src) {
        console.log('Populating inputs from config source...');
        const matchVal = name => {
            // Updated regex to handle spaces, tabs, and optional semicolons
            const regex = new RegExp(`^\\s*${name}\\s*=\\s*([-\\d\\.]+)\\s*;?\\s*(?:--.*)?$`, "m");
            const m = src.match(regex);
            return m ? m[1] : null;
        };

        // 1. MIPI Timing & Base Config
        const ids = ['h-sync', 'h-bp', 'h-adr', 'h-fp', 'v-sync', 'v-bp', 'v-adr', 'v-fp', 'pixel-clock', 'mipi-lane', 'pixel-format'];
        ids.forEach(id => {
            const el = document.getElementById(id);
            if (!el) return;

            // Map UI ID to Lua Variable Name
            let luaKey = id.replace(/-/g, '_');
            if (luaKey === 'pixel_clock') luaKey = 'clk';
            else if (luaKey === 'mipi_lane') luaKey = 'lanes';
            else if (luaKey.includes('adr')) luaKey = luaKey.replace('adr', 'active');

            const val = matchVal(luaKey);
            if (val !== null) {
                el.value = val;
                console.log(`Matched ${luaKey} -> ${id}: ${val}`);
            }
        });

        // 3. Protocol
        const protocolVal = src.match(/^\s*mipi_protocol\s*=\s*"(.*?)"/m);
        if (protocolVal && document.getElementById('mipi-protocol')) {
            document.getElementById('mipi-protocol').value = protocolVal[1];
        }

        // 2. Power Settings
        const powerNames = ["VCC", "IOVCC", "VSP", "VSN", "AVDD", "VDD", "ELVDD", "ELVSS"];
        powerNames.forEach(n => {
            const fields = [
                { suffix: 'en', lua: `${n}_EN` },
                { suffix: 'voltage', lua: `${n}_VOLT` },
                { suffix: 'limit', lua: `${n}_CURR_LIMIT` }
            ];
            fields.forEach(f => {
                const elId = `power-${n}-${f.suffix}`;
                const el = document.getElementById(elId);
                const val = matchVal(f.lua);
                if (el && val !== null) {
                    el.value = val;
                    if (f.suffix === 'en') syncPowerCardState(el);
                    console.log(`Matched ${f.lua} -> ${elId}: ${val}`);
                }
            });
        });

        updateMetrics();
    }

    function parseNumber(v) { return parseFloat(String(v).replace(/[^\d.]/g, '')) || 0; }

    // --- 9. Socket.IO & Initial Load ---
    const socket = io();
    socket.on('lua_log', data => {
        const manager = logManagerForMode(data.mode);
        if (data.msg) manager.addLog(data.msg, data.msg.toLowerCase().includes('error') ? 'error' : 'info');
    });

    function setTbShown(el, shown) {
        if (!el) return;
        el.classList.toggle('is-hidden', !shown);
        el.style.removeProperty('display');
    }

    function setLuaSlotRunning(mode, running) {
        const ids = {
            fg: ['run-lua-btn', 'stop-lua-btn'],
            bg: ['run-bg-btn', 'stop-bg-btn'],
            bg2: ['run-bg2-btn', 'stop-bg2-btn']
        };
        const pair = ids[mode];
        if (!pair) return;
        setTbShown(document.getElementById(pair[0]), !running);
        setTbShown(document.getElementById(pair[1]), running);
        if (mode === 'fg') {
            setTbShown(document.getElementById('debug-lua-btn'), !running);
            if (!running) {
                debugRunPath = null;
                applyDebugPauseUi(null);
            }
        }
    }

    socket.on('lua_status', data => {
        setLuaSlotRunning(data.mode, !!data.running);
    });

    const runBtn = document.getElementById('run-lua-btn');
    if (runBtn) runBtn.onclick = () => {
        switchBottomTab('console-output');
        fgLogManager.clear();
        fetch('/execute', { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify({ code: editor.getValue() }) });
    };

    function startDebugRun() {
        const debugBtn = document.getElementById('debug-lua-btn');
        if (debugBtn && debugBtn.classList.contains('is-hidden')) return;
        switchBottomTab('console-output');
        fgLogManager.clear();
        debugRunPath = currentFile;
        fetch('/execute', {
            method: 'POST',
            headers: { 'Content-Type': 'application/json' },
            body: JSON.stringify({
                code: editor.getValue(),
                debug: true,
                breakpoints: currentBreakpoints()
            })
        });
    }

    const debugBtn = document.getElementById('debug-lua-btn');
    if (debugBtn) debugBtn.onclick = startDebugRun;

    const runBgBtn = document.getElementById('run-bg-btn');
    if (runBgBtn) runBgBtn.onclick = () => {
        switchBottomTab('bg-console-output');
        bgLogManager.clear();
        fetch('/execute/start', { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify({ code: editor.getValue(), slot: 'bg' }) });
    };

    const runBg2Btn = document.getElementById('run-bg2-btn');
    if (runBg2Btn) runBg2Btn.onclick = () => {
        switchBottomTab('bg2-console-output');
        bg2LogManager.clear();
        fetch('/execute/start', { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify({ code: editor.getValue(), slot: 'bg2' }) });
    };

    const stopBtn = document.getElementById('stop-lua-btn');
    if (stopBtn) stopBtn.onclick = () => fetch('/execute/stop?mode=fg', { method: 'POST' });

    const stopBgBtn = document.getElementById('stop-bg-btn');
    if (stopBgBtn) stopBgBtn.onclick = () => fetch('/execute/stop?mode=bg', { method: 'POST' });

    const stopBg2Btn = document.getElementById('stop-bg2-btn');
    if (stopBg2Btn) stopBg2Btn.onclick = () => fetch('/execute/stop?mode=bg2', { method: 'POST' });

    const stopAllLuaBtn = document.getElementById('stop-all-lua-btn');
    if (stopAllLuaBtn) stopAllLuaBtn.onclick = () => fetch('/execute/stop?mode=both', { method: 'POST' });

    socket.on('lua_pause', data => {
        if (!data || !['fg', 'bg', 'bg2'].includes(data.mode)) return;
        const state = data.state || {};
        if (state.paused && state.reason === 'continue') pausedSlots[data.mode] = state;
        else delete pausedSlots[data.mode];
        updateContinueBtn();
        if (data.mode === 'fg') applyDebugPauseUi(state);
    });

    function breakpointKey() {
        return currentFile || '';
    }

    function getBreakpointSet() {
        const k = breakpointKey();
        if (!breakpointsByPath[k]) breakpointsByPath[k] = new Set();
        return breakpointsByPath[k];
    }

    function currentBreakpoints() {
        return Array.from(getBreakpointSet()).sort((a, b) => a - b);
    }

    function makeBreakpointMarker() {
        const el = document.createElement('div');
        el.className = 'cm-breakpoint-marker';
        return el;
    }

    function refreshBreakpointGutters() {
        if (!editor || !editor.clearGutter) return;
        editor.clearGutter('cm-breakpoints');
        getBreakpointSet().forEach((line1) => {
            if (line1 < 1) return;
            editor.setGutterMarker(line1 - 1, 'cm-breakpoints', makeBreakpointMarker());
        });
    }

    function toggleBreakpointAt(line0) {
        const set = getBreakpointSet();
        const line1 = line0 + 1;
        if (set.has(line1)) set.delete(line1);
        else set.add(line1);
        refreshBreakpointGutters();
    }

    function clearDebugLine() {
        if (debugLineHandle != null && editor && editor.removeLineClass) {
            try {
                editor.removeLineClass(debugLineHandle, 'background', 'debug-current-line');
            } catch (e) { /* 行已不存在 */ }
        }
        debugLineHandle = null;
    }

    function setDebugLine(line1) {
        clearDebugLine();
        if (!editor || !editor.addLineClass || !line1 || line1 < 1) return;
        const line0 = line1 - 1;
        debugLineHandle = editor.addLineClass(line0, 'background', 'debug-current-line');
        if (editor.scrollIntoView) editor.scrollIntoView({ line: line0, ch: 0 }, 80);
    }

    function renderLocals(locals) {
        const box = document.getElementById('debug-locals');
        const body = document.getElementById('debug-locals-body');
        if (!box || !body) return;
        if (!locals) {
            box.hidden = true;
            body.textContent = '';
            return;
        }
        body.innerHTML = '';
        const names = Object.keys(locals);
        if (!names.length) {
            const empty = document.createElement('span');
            empty.className = 'debug-local-item';
            empty.textContent = '(无)';
            body.appendChild(empty);
        } else {
            names.forEach((name) => {
                const item = document.createElement('span');
                item.className = 'debug-local-item';
                const nk = document.createElement('span');
                nk.className = 'debug-local-name';
                nk.textContent = name;
                item.appendChild(nk);
                item.appendChild(document.createTextNode(' = ' + locals[name]));
                body.appendChild(item);
            });
        }
        box.hidden = false;
    }

    function setStepEnabled(on) {
        const btn = document.getElementById('step-over-lua-btn');
        if (!btn) return;
        btn.classList.toggle('enabled', !!on);
        if (on) btn.removeAttribute('disabled');
        else btn.setAttribute('disabled', 'disabled');
    }

    function applyDebugPauseUi(state) {
        lastDebugPause = state;
        const paused = !!(state && state.paused && state.debug && state.line);
        setStepEnabled(paused);
        if (paused) {
            const sameFile = !debugRunPath || currentFile === debugRunPath;
            if (sameFile) setDebugLine(state.line);
            else clearDebugLine();
            renderLocals(state.locals || {});
        } else {
            // 继续、单步间隙或脚本结束：清当前行高亮并收起变量条
            clearDebugLine();
            renderLocals(null);
        }
    }

    if (editor && typeof editor.on === 'function') {
        editor.on('gutterClick', function (cm, line, gutter) {
            if (gutter !== 'cm-breakpoints' && gutter !== 'CodeMirror-linenumbers') return;
            toggleBreakpointAt(line);
        });
    }

    // --- 9.1 Breakpoint Continue Button ---
    const continueBtn = document.getElementById('continue-lua-btn');
    let pausedSlots = {};

    function updateContinueBtn() {
        if (!continueBtn) return;
        const badge = document.getElementById('continue-lua-badge');
        const slots = Object.keys(pausedSlots);
        if (slots.length > 0) {
            const s = slots[0];
            const lbl = pausedSlots[s].label ? `: ${pausedSlots[s].label}` : '';
            continueBtn.classList.add('breakpoint-active');
            continueBtn.title = `继续 (F8 / F5) (${s}${lbl})`;
            if (badge) {
                badge.textContent = `${s}${lbl}`;
                badge.classList.remove('is-hidden');
            }
        } else {
            continueBtn.classList.remove('breakpoint-active');
            continueBtn.title = '继续 (F8 / F5)：唤醒断点或调试暂停';
            if (badge) {
                badge.textContent = '';
                badge.classList.add('is-hidden');
            }
        }
    }

    let pausePollPending = false;
    async function pollPauseStatus() {
        if (document.hidden || pausePollPending) return;
        pausePollPending = true;
        const controller = new AbortController();
        const timeout = setTimeout(() => controller.abort(), 5000);
        try {
            const res = await fetch('/execute/pause_status', { signal: controller.signal });
            if (!res.ok) return;
            const data = await res.json();
            pausedSlots = {};
            ['fg', 'bg', 'bg2'].forEach(s => {
                const st = data[s];
                if (st && st.paused && st.reason === 'continue') pausedSlots[s] = st;
            });
            updateContinueBtn();
            const fg = data.fg;
            if (fg && fg.paused && fg.debug) applyDebugPauseUi(fg);
            else if (fg && !fg.paused) applyDebugPauseUi(fg);
        } catch (e) { /* 轮询失败静默, 下轮重试 */ }
        finally {
            clearTimeout(timeout);
            pausePollPending = false;
        }
    }

    if (continueBtn) {
        continueBtn.onclick = () => continueLuaPause(false);
        setInterval(pollPauseStatus, 10000);
        socket.on('connect', pollPauseStatus);
        document.addEventListener('visibilitychange', () => {
            if (!document.hidden) pollPauseStatus();
        });
        pollPauseStatus();
    }

    function isLuaPaused() {
        if (Object.keys(pausedSlots).length > 0) return true;
        return !!(lastDebugPause && lastDebugPause.paused);
    }

    async function continueLuaPause(fromHotkey) {
        const slots = Object.keys(pausedSlots);
        if (fromHotkey && !slots.length) return;
        const mode = slots[0] || 'bg';
        try {
            const res = await fetch('/execute/resume', {
                method: 'POST',
                headers: { 'Content-Type': 'application/json' },
                body: JSON.stringify({ mode })
            });
            const data = await res.json();
            if (data.success) {
                fgLogManager.addLog(`[断点] ${mode} 已继续 (action: ${data.action || 'pause_continue'})`, 'info');
            } else {
                fgLogManager.addLog(`[断点] 继续失败: ${data.error || '未知错误'}`, 'error');
            }
        } catch (e) {
            fgLogManager.addLog(`[断点] 继续请求失败: ${e}`, 'error');
        }
        pollPauseStatus();
    }

    const stepOverBtn = document.getElementById('step-over-lua-btn');
    async function stepOverLua() {
        if (!stepOverBtn || stepOverBtn.disabled || !stepOverBtn.classList.contains('enabled')) return;
        const slots = Object.keys(pausedSlots);
        const mode = slots[0] || 'fg';
        try {
            const res = await fetch('/execute/step', {
                method: 'POST',
                headers: { 'Content-Type': 'application/json' },
                body: JSON.stringify({ mode, action: 'over' })
            });
            const data = await res.json();
            if (data.success) {
                fgLogManager.addLog(`[调试] ${mode} 单步跳过`, 'info');
            } else {
                fgLogManager.addLog(`[调试] 单步失败: ${data.error || '未知错误'}`, 'error');
            }
        } catch (e) {
            fgLogManager.addLog(`[调试] 单步请求失败: ${e}`, 'error');
        }
        pollPauseStatus();
    }
    if (stepOverBtn) stepOverBtn.onclick = stepOverLua;

    function stopFgLua() {
        const stopBtn = document.getElementById('stop-lua-btn');
        if (!stopBtn || stopBtn.classList.contains('is-hidden')) return;
        fetch('/execute/stop?mode=fg', { method: 'POST' });
    }

    function toggleBreakpointAtCursor() {
        if (!editor || typeof editor.getCursor !== 'function') return;
        toggleBreakpointAt(editor.getCursor().line);
    }

    function startOrContinueDebug() {
        if (isLuaPaused()) {
            continueLuaPause(true);
            return;
        }
        startDebugRun();
    }

    function isDebugHotkeyTypingTarget(el) {
        if (!el || !el.tagName) return false;
        if (el.id === 'lua-code') return false;
        if (el.closest && el.closest('.CodeMirror')) return false;
        if (el.isContentEditable) return true;
        const tag = el.tagName;
        return tag === 'INPUT' || tag === 'TEXTAREA' || tag === 'SELECT';
    }

    document.addEventListener('keydown', (e) => {
        if (e.altKey || e.ctrlKey || e.metaKey) return;
        // 编辑器内由 CodeMirror keymap 处理，避免 F5 触发两次
        if (e.target && e.target.closest && e.target.closest('.CodeMirror')) return;
        if (isDebugHotkeyTypingTarget(e.target)) return;
        if (e.key === 'F5') {
            e.preventDefault();
            if (e.shiftKey) stopFgLua();
            else startOrContinueDebug();
            return;
        }
        if (e.shiftKey) return;
        if (e.key === 'F8') {
            e.preventDefault();
            continueLuaPause(true);
            return;
        }
        if (e.key === 'F9') {
            e.preventDefault();
            toggleBreakpointAtCursor();
            return;
        }
        if (e.key === 'F10') {
            e.preventDefault();
            stepOverLua();
        }
    });

    if (editor && typeof editor.addKeyMap === 'function') {
        editor.addKeyMap({
            'F5': function () { startOrContinueDebug(); },
            'Shift-F5': function () { stopFgLua(); },
            'F8': function () { continueLuaPause(true); },
            'F9': function () { toggleBreakpointAtCursor(); },
            'F10': function () { stepOverLua(); }
        });
    }

    // --- 11. Image Management Logic ---
    const imageListContainer = document.getElementById('image-list-container');
    const imageUploadBtn = document.getElementById('image-upload-btn');
    const imageRefreshBtn = document.getElementById('image-refresh-btn');
    const imageUploadInput = document.getElementById('image-upload-input');
    const imageNewFolderBtn = document.getElementById('image-new-folder-btn');
    const imagePrevBtn = document.getElementById('image-prev-btn');
    const imageNextBtn = document.getElementById('image-next-btn');
    const imageNavigationStatus = document.getElementById('image-navigation-status');
    let displayedImagePath = null;
    let imageDisplayBusy = false;
    let imagesLoading = false;
    let imageLoadSequence = 0;
    let imageNavigationError = '';
    let draggedItem = null;

    function joinImagePath(dir, name) {
        const a = String(dir || '').replace(/\\/g, '/').replace(/^\/+|\/+$/g, '');
        const b = String(name || '').replace(/\\/g, '/').replace(/^\/+|\/+$/g, '');
        if (!a) return b;
        if (!b) return a;
        return a + '/' + b;
    }

    function escapeHtml(s) {
        return String(s)
            .replace(/&/g, '&amp;')
            .replace(/</g, '&lt;')
            .replace(/>/g, '&gt;')
            .replace(/"/g, '&quot;');
    }

    function imageRelUrl(rel) {
        return '/images/' + String(rel || '').split('/').filter(Boolean).map(encodeURIComponent).join('/');
    }

    function renderImageBreadcrumb() {
        const el = document.getElementById('image-breadcrumb');
        if (!el) return;
        el.innerHTML = '';
        const root = document.createElement('button');
        root.type = 'button';
        root.className = 'image-crumb';
        root.textContent = '图库';
        root.onclick = () => { imageBrowsePath = ''; loadImages(); };
        el.appendChild(root);
        const parts = imageBrowsePath ? imageBrowsePath.split('/').filter(Boolean) : [];
        let acc = '';
        parts.forEach((part) => {
            acc = joinImagePath(acc, part);
            const sep = document.createElement('span');
            sep.className = 'image-crumb-sep';
            sep.textContent = '›';
            el.appendChild(sep);
            const btn = document.createElement('button');
            btn.type = 'button';
            btn.className = 'image-crumb';
            btn.textContent = part;
            const target = acc;
            btn.onclick = () => { imageBrowsePath = target; loadImages(); };
            el.appendChild(btn);
        });
    }

    const IMAGE_DEL_SVG = '<svg viewBox="0 0 16 16" aria-hidden="true"><path fill="currentColor" d="M6.4 2h3.2l.5 1.2H13v1.2H3V3.2h2.9L6.4 2zM4.2 5.6h7.6V13a1 1 0 0 1-1 1H5.2a1 1 0 0 1-1-1V5.6zm2 1.4v6h1.2v-6H6.2zm2.4 0v6h1.2v-6H8.6z"/></svg>';
    const IMAGE_FOLDER_SVG = '<svg class="image-folder-icon" viewBox="0 0 24 24" aria-hidden="true"><path fill="currentColor" d="M10 4H4c-1.1 0-2 .9-2 2v12c0 1.1.9 2 2 2h16c1.1 0 2-.9 2-2V8c0-1.1-.9-2-2-2h-8l-2-2z"/></svg>';
    const IMAGE_SORT_KEY = 'gcv5_image_sort';
    const IMAGE_SORT_MODES = new Set(['custom', 'name', 'name-desc', 'mtime', 'mtime-desc', 'size', 'size-desc']);
    let imageSortMode = localStorage.getItem(IMAGE_SORT_KEY) || 'custom';
    if (!IMAGE_SORT_MODES.has(imageSortMode)) imageSortMode = 'custom';
    const imageSortSelect = document.getElementById('image-sort-select');
    const imageUploadProgress = document.getElementById('image-upload-progress');
    const imageUploadProgressText = document.getElementById('image-upload-progress-text');
    const imageUploadProgressPct = document.getElementById('image-upload-progress-pct');
    const imageUploadProgressBar = document.getElementById('image-upload-progress-bar');
    let imageUploading = false;

    function syncImageSortSelect() {
        if (imageSortSelect) imageSortSelect.value = imageSortMode;
    }
    syncImageSortSelect();
    if (imageSortSelect) {
        imageSortSelect.onchange = () => {
            const v = imageSortSelect.value;
            imageSortMode = IMAGE_SORT_MODES.has(v) ? v : 'custom';
            localStorage.setItem(IMAGE_SORT_KEY, imageSortMode);
            renderImages();
        };
    }

    function cmpImageName(a, b) {
        return String(a || '').localeCompare(String(b || ''), undefined, { numeric: true, sensitivity: 'base' });
    }

    function sortImageItems(items, mode, isFolder) {
        const list = (items || []).slice();
        if (!mode || mode === 'custom') return list;
        const desc = mode.endsWith('-desc');
        let key = mode.replace(/-desc$/, '');
        if (isFolder && key === 'size') key = 'name';
        list.sort((a, b) => {
            let r = 0;
            if (key === 'mtime') r = (Number(a.mtime) || 0) - (Number(b.mtime) || 0);
            else if (key === 'size') r = (Number(a.size) || 0) - (Number(b.size) || 0);
            else r = cmpImageName(a.name || a, b.name || b);
            return desc ? -r : r;
        });
        return list;
    }

    function displayedImageFolders() {
        return sortImageItems(currentImageFolders, imageSortMode, true);
    }

    function displayedImageList() {
        return sortImageItems(currentImageList, imageSortMode, false);
    }

    function setImageUploadProgress(text, pct) {
        const n = Math.max(0, Math.min(100, Math.round(pct || 0)));
        if (imageUploadProgressText) imageUploadProgressText.textContent = text || '上传中…';
        if (imageUploadProgressPct) imageUploadProgressPct.textContent = n + '%';
        if (imageUploadProgressBar) imageUploadProgressBar.style.width = n + '%';
    }

    function showImageUploadProgress(on) {
        if (!imageUploadProgress) return;
        if (on) {
            imageUploadProgress.hidden = false;
            setImageUploadProgress('准备上传…', 0);
        } else {
            imageUploadProgress.hidden = true;
            setImageUploadProgress('', 0);
        }
    }

    function xhrUploadImageFile(file, dest, onProgress) {
        return new Promise((resolve, reject) => {
            const xhr = new XMLHttpRequest();
            xhr.open('POST', '/images/upload');
            xhr.upload.onprogress = (e) => {
                if (typeof onProgress === 'function' && e.lengthComputable) {
                    onProgress(e.loaded, e.total);
                }
            };
            xhr.onload = () => {
                let data = {};
                try { data = JSON.parse(xhr.responseText || '{}'); } catch (err) { data = {}; }
                if (xhr.status >= 200 && xhr.status < 300 && data.success) resolve(data);
                else reject(new Error(data.error || ('上传失败 HTTP ' + xhr.status)));
            };
            xhr.onerror = () => reject(new Error('网络错误'));
            xhr.onabort = () => reject(new Error('已取消'));
            const formData = new FormData();
            formData.append('file', file);
            formData.append('dest', dest || '');
            xhr.send(formData);
        });
    }

    async function uploadImageFiles(fileList) {
        const files = Array.from(fileList || []).filter(Boolean);
        if (!files.length || imageUploading) return;
        imageUploading = true;
        if (imageUploadBtn) imageUploadBtn.disabled = true;
        showImageUploadProgress(true);
        const dest = imageBrowsePath;
        const totalBytes = files.reduce((sum, f) => sum + (f.size || 0), 0) || 1;
        let doneBytes = 0;
        try {
            for (let i = 0; i < files.length; i++) {
                const file = files[i];
                const label = `${i + 1}/${files.length} ${file.name}`;
                setImageUploadProgress(label, (doneBytes / totalBytes) * 100);
                await xhrUploadImageFile(file, dest, (loaded, total) => {
                    const part = total ? loaded : 0;
                    setImageUploadProgress(label, ((doneBytes + part) / totalBytes) * 100);
                });
                doneBytes += file.size || 0;
                setImageUploadProgress(label, (doneBytes / totalBytes) * 100);
            }
            setImageUploadProgress('上传完成', 100);
            loadImages();
        } catch (err) {
            setImageUploadProgress('上传失败', 0);
            alert('上传图片失败: ' + err);
            loadImages();
        } finally {
            imageUploading = false;
            if (imageUploadBtn) imageUploadBtn.disabled = false;
            if (imageUploadInput) imageUploadInput.value = '';
            setTimeout(() => {
                if (!imageUploading) showImageUploadProgress(false);
            }, 700);
        }
    }

    function loadImages() {
        if (!imageListContainer) return;
        const sequence = ++imageLoadSequence;
        imagesLoading = true;
        imageNavigationError = '';
        syncImageNavigation();
        renderImageBreadcrumb();
        imageListContainer.innerHTML = '<div class="image-grid-msg">正在加载…</div>';
        const q = imageBrowsePath ? ('?dir=' + encodeURIComponent(imageBrowsePath)) : '';
        fetch('/images' + q)
            .then(async res => {
                const data = await res.json();
                if (!res.ok || data.error) throw new Error(data.error || '加载图片失败');
                return data;
            })
            .then(data => {
                if (sequence !== imageLoadSequence) return;
                currentImageList = data.images || [];
                currentImageFolders = data.folders || [];
                if (typeof data.cwd === 'string') imageBrowsePath = data.cwd;
                imagesLoading = false;
                renderImages();
            })
            .catch(err => {
                if (sequence !== imageLoadSequence) return;
                console.error('Failed to load images:', err);
                currentImageList = [];
                currentImageFolders = [];
                imagesLoading = false;
                imageNavigationError = '加载图片失败，请刷新';
                syncImageNavigation();
                imageListContainer.innerHTML = '<div class="image-grid-msg">加载图片失败</div>';
            });
    }

    function renderImages() {
        if (!imageListContainer) return;
        imageListContainer.innerHTML = '';
        const folders = displayedImageFolders();
        const images = displayedImageList();
        syncImageNavigation();
        if (!folders.length && !images.length) {
            imageListContainer.innerHTML = '<div class="image-grid-msg">此文件夹是空的</div>';
            return;
        }

        folders.forEach((folder) => {
            const name = folder.name || folder.path;
            const rel = folder.path || joinImagePath(imageBrowsePath, name);
            const safeName = escapeHtml(name);
            const card = document.createElement('div');
            card.className = 'image-card folder-card';
            card.innerHTML = `
                <div class="image-thumb-wrap">
                    <div class="image-thumb image-thumb-folder" title="${safeName}">${IMAGE_FOLDER_SVG}</div>
                    <button type="button" class="image-btn-del" title="删除文件夹">${IMAGE_DEL_SVG}</button>
                </div>
                <div class="image-name" title="${safeName}">${safeName}</div>
            `;
            card.onclick = (e) => {
                if (e.target.closest('.image-btn-del')) return;
                imageBrowsePath = rel;
                loadImages();
            };
            card.querySelector('.image-btn-del').onclick = (e) => {
                e.stopPropagation();
                if (confirm(`确定删除文件夹 ${name} 及其全部内容吗?`)) {
                    deleteImage(rel);
                }
            };
            imageListContainer.appendChild(card);
        });

        images.forEach((imgData, index) => {
            const name = typeof imgData === 'object' ? imgData.name : imgData;
            const rel = (typeof imgData === 'object' && imgData.path) ? imgData.path : joinImagePath(imageBrowsePath, name);
            const isBin = (typeof imgData === 'object' && imgData.type === 'bin')
                || name.toLowerCase().endsWith('.bin');
            const safeName = escapeHtml(name);
            const card = document.createElement('div');
            card.className = 'image-card';
            card.dataset.imagePath = rel;
            card.classList.toggle('is-displayed', rel === displayedImagePath);
            card.draggable = true;
            card.dataset.index = index;
            const thumbInner = isBin
                ? `<div class="image-thumb image-thumb-bin" title="${safeName}&#10;单击插入路径, 双击上屏"><span class="bin-badge">BIN</span></div>`
                : `<img src="${imageRelUrl(rel)}" class="image-thumb" alt="${safeName}" title="${safeName}&#10;单击插入路径, 双击上屏" loading="lazy">`;
            card.innerHTML = `
                <div class="image-thumb-wrap">
                    ${thumbInner}
                    <button type="button" class="image-btn-del" title="删除">${IMAGE_DEL_SVG}</button>
                </div>
                <div class="image-name" title="${safeName}">${safeName}</div>
            `;

            const thumb = card.querySelector('.image-thumb');
            let insertTimer = null;
            thumb.onclick = (e) => {
                e.stopPropagation();
                if (insertTimer) clearTimeout(insertTimer);
                insertTimer = setTimeout(() => {
                    insertTimer = null;
                    const path = `lua_scripts/images/${rel}`;
                    if (editor && editor.getDoc) {
                        const doc = editor.getDoc();
                        doc.replaceRange(`"${path}"`, doc.getCursor());
                    }
                }, 280);
            };
            thumb.ondblclick = (e) => {
                e.preventDefault();
                e.stopPropagation();
                if (insertTimer) {
                    clearTimeout(insertTimer);
                    insertTimer = null;
                }
                showOnDisplay(rel, isBin);
            };

            card.querySelector('.image-btn-del').onclick = (e) => {
                e.stopPropagation();
                if (confirm(`确定要删除图片 ${name} 吗?`)) {
                    deleteImage(rel);
                }
            };

            card.addEventListener('dragstart', (e) => {
                draggedItem = card;
                card.classList.add('dragging');
                e.dataTransfer.effectAllowed = 'move';
            });
            card.addEventListener('dragend', () => {
                draggedItem = null;
                card.classList.remove('dragging');
                document.querySelectorAll('.image-card').forEach(c => c.classList.remove('drag-over'));
            });
            card.addEventListener('dragover', (e) => {
                e.preventDefault();
                if (card !== draggedItem) card.classList.add('drag-over');
            });
            card.addEventListener('dragleave', () => card.classList.remove('drag-over'));
            card.addEventListener('drop', (e) => {
                e.preventDefault();
                if (card !== draggedItem) {
                    const display = displayedImageList();
                    const fromIndex = parseInt(draggedItem.dataset.index, 10);
                    const toIndex = parseInt(card.dataset.index, 10);
                    const item = display.splice(fromIndex, 1)[0];
                    display.splice(toIndex, 0, item);
                    currentImageList = display;
                    imageSortMode = 'custom';
                    localStorage.setItem(IMAGE_SORT_KEY, imageSortMode);
                    syncImageSortSelect();
                    saveImageOrder();
                    renderImages();
                    saveConfigLua();
                }
            });

            imageListContainer.appendChild(card);
        });
    }

    function saveImageOrder() {
        const order = currentImageList.map(img => typeof img === 'object' ? img.name : img);
        fetch('/images/order', {
            method: 'POST',
            headers: { 'Content-Type': 'application/json' },
            body: JSON.stringify({ dir: imageBrowsePath, order })
        }).then(res => res.json()).then(data => {
            if (!data.success) console.error('Failed to save image order:', data.error);
        });
    }

    function deleteImage(name) {
        fetch(imageRelUrl(name), { method: 'DELETE' })
            .then(res => res.json())
            .then(data => {
                if (data.success) loadImages();
                else alert('删除失败: ' + data.error);
            });
    }

    // 双击卡片上屏: 图片 → gui.set_image, bin → gui.display_bin
    function imageEntry(item) {
        const name = typeof item === 'object' ? item.name : item;
        return {
            name,
            path: (typeof item === 'object' && item.path) || joinImagePath(imageBrowsePath, name),
            isBin: (typeof item === 'object' && item.type === 'bin') || name.toLowerCase().endsWith('.bin')
        };
    }

    function syncImageNavigation() {
        const images = displayedImageList().map(imageEntry);
        const index = images.findIndex(item => item.path === displayedImagePath);
        const disabled = imagesLoading || imageDisplayBusy || !images.length;
        if (imagePrevBtn) imagePrevBtn.disabled = disabled;
        if (imageNextBtn) imageNextBtn.disabled = disabled;
        if (imageNavigationStatus) {
            const message = imagesLoading ? '正在加载…'
                : imageDisplayBusy ? '正在上屏…'
                : imageNavigationError || (!images.length ? '当前文件夹没有图片'
                : index < 0 ? `共 ${images.length} 张 · 尚未切图`
                : `${index + 1} / ${images.length} · ${images[index].name}`);
            imageNavigationStatus.textContent = message;
            imageNavigationStatus.title = message;
            imageNavigationStatus.classList.toggle('is-error', !!imageNavigationError);
        }
        if (imageListContainer) {
            imageListContainer.querySelectorAll('[data-image-path]').forEach(card => {
                card.classList.toggle('is-displayed', card.dataset.imagePath === displayedImagePath);
            });
        }
    }

    async function navigateImage(direction) {
        if (imagesLoading || imageDisplayBusy) return;
        const images = displayedImageList().map(imageEntry);
        if (!images.length) return;
        const current = images.findIndex(item => item.path === displayedImagePath);
        const index = current < 0 ? (direction > 0 ? 0 : images.length - 1)
            : (current + direction + images.length) % images.length;
        const item = images[index];
        if (await showOnDisplay(item.path, item.isBin)) {
            const card = Array.from(imageListContainer.querySelectorAll('[data-image-path]'))
                .find(element => element.dataset.imagePath === item.path);
            if (card) card.scrollIntoView({ block: 'nearest', inline: 'nearest' });
        }
    }

    if (imagePrevBtn) imagePrevBtn.onclick = () => navigateImage(-1);
    if (imageNextBtn) imageNextBtn.onclick = () => navigateImage(1);
    document.addEventListener('keydown', event => {
        if (event.defaultPrevented || event.repeat || event.isComposing
            || event.altKey || event.ctrlKey || event.metaKey || event.shiftKey) return;
        if (event.key !== 'ArrowLeft' && event.key !== 'ArrowRight') return;
        const panel = document.getElementById('pattern-content');
        if (!panel || !panel.classList.contains('active')) return;
        const target = event.target;
        if (target && (target.isContentEditable || target.closest('input, textarea, select, .CodeMirror, [role="dialog"], dialog'))) return;
        // Keep navigation in the editor/file tree and other panels independent.
        if (target !== document.body && !panel.contains(target)
            && !target.closest('[data-right-target="pattern-content"]')) return;
        if (imagesLoading || imageDisplayBusy || !currentImageList.length) return;
        event.preventDefault();
        navigateImage(event.key === 'ArrowLeft' ? -1 : 1);
    });

    async function showOnDisplay(name, isBin) {
        if (imageDisplayBusy) return false;
        imageDisplayBusy = true;
        imageNavigationError = '';
        syncImageNavigation();
        const body = { filename: name };
        if (isBin) {
            const m = name.match(/(\d+)\s*[xX]\s*(\d+)/);
            if (m) {
                body.width = parseInt(m[1], 10);
                body.height = parseInt(m[2], 10);
            }
        }
        const cmd = isBin ? 'display_bin' : 'set_image';
        fgLogManager.addLog(`[GUI] ${cmd}(${name}) ...`, 'info');
        try {
            const res = await fetch('/images/show', {
                method: 'POST',
                headers: { 'Content-Type': 'application/json' },
                body: JSON.stringify(body)
            });
            const data = await res.json();
            if (!res.ok || !data || data.error || data.success === false) {
                throw new Error((data && data.error) || '上屏失败');
            }
            displayedImagePath = name;
            fgLogManager.addLog(`[GUI] ${name} 已上屏`, 'info');
            return true;
        } catch (err) {
            imageNavigationError = `上屏失败：${err.message || err}`;
            fgLogManager.addLog(`[GUI] ${name} 上屏失败: ${err}`, 'error');
            return false;
        } finally {
            imageDisplayBusy = false;
            syncImageNavigation();
        }
    }

    function hexToRgb(hex) {
        const m = /^#?([0-9a-f]{6})$/i.exec(String(hex || ''));
        if (!m) return { r: 255, g: 0, b: 0 };
        const n = parseInt(m[1], 16);
        return { r: (n >> 16) & 255, g: (n >> 8) & 255, b: n & 255 };
    }

    function fillPatternSizeFromTiming() {
        const wEl = document.getElementById('pattern-width');
        const hEl = document.getElementById('pattern-height');
        const w = parseInt((document.getElementById('h-adr') || {}).value, 10);
        const h = parseInt((document.getElementById('v-adr') || {}).value, 10);
        if (wEl && w >= 8) wEl.value = String(w);
        if (hEl && h >= 8) hEl.value = String(h);
    }

    function syncPatternParamRows() {
        const kind = (document.getElementById('pattern-kind') || {}).value || 'colorbar';
        const solidRow = document.getElementById('pattern-solid-row');
        const cellRow = document.getElementById('pattern-cell-row');
        if (solidRow) solidRow.hidden = kind !== 'solid';
        if (cellRow) cellRow.hidden = kind !== 'checker' && kind !== 'grid';
    }

    function setPatternStatus(text, ok) {
        const el = document.getElementById('pattern-status');
        if (!el) return;
        el.textContent = text || '';
        el.classList.toggle('is-error', ok === false);
        el.classList.toggle('is-ok', ok === true);
    }

    function patternPayload() {
        const kind = document.getElementById('pattern-kind').value;
        const width = parseInt(document.getElementById('pattern-width').value, 10);
        const height = parseInt(document.getElementById('pattern-height').value, 10);
        const cell = parseInt(document.getElementById('pattern-cell').value, 10) || 32;
        const rgb = hexToRgb(document.getElementById('pattern-color').value);
        return { kind, width, height, cell, r: rgb.r, g: rgb.g, b: rgb.b };
    }

    async function generatePattern(mode) {
        const body = patternPayload();
        if (mode === 'save') {
            body.save = true;
            body.show = false;
            body.dest = imageBrowsePath;
        } else {
            body.save = false;
            body.show = true;
        }
        setPatternStatus(mode === 'save' ? '正在生成到图库…' : '正在显示…');
        try {
            const res = await fetch('/images/pattern', {
                method: 'POST',
                headers: { 'Content-Type': 'application/json' },
                body: JSON.stringify(body)
            });
            const data = await res.json();
            if (!data.success) {
                setPatternStatus(data.error || (mode === 'save' ? '生成失败' : '显示失败'), false);
                return;
            }
            if (data.saved) {
                const shown = data.path || data.filename;
                setPatternStatus(`已保存 ${shown} (${data.width}×${data.height})`, true);
                loadImages();
            } else {
                setPatternStatus(`已显示 ${data.width}×${data.height}（未写入图库）`, true);
            }
        } catch (err) {
            setPatternStatus(String(err), false);
        }
    }

    (function bindPatternUi() {
        const kindEl = document.getElementById('pattern-kind');
        if (kindEl) kindEl.onchange = syncPatternParamRows;
        syncPatternParamRows();

        const fillBtn = document.getElementById('pattern-fill-timing-btn');
        if (fillBtn) fillBtn.onclick = fillPatternSizeFromTiming;

        const saveBtn = document.getElementById('pattern-save-btn');
        if (saveBtn) saveBtn.onclick = () => generatePattern('save');
        const showBtn = document.getElementById('pattern-show-btn');
        if (showBtn) showBtn.onclick = () => generatePattern('show');

        const swatches = document.getElementById('pattern-swatches');
        const colorEl = document.getElementById('pattern-color');
        if (swatches && colorEl) {
            const presets = [
                ['#000000', '黑'], ['#ffffff', '白'], ['#808080', '灰'],
                ['#ff0000', '红'], ['#00ff00', '绿'], ['#0000ff', '蓝'],
                ['#ffff00', '黄'], ['#00ffff', '青'], ['#ff00ff', '品红']
            ];
            presets.forEach(([hex, label]) => {
                const btn = document.createElement('button');
                btn.type = 'button';
                btn.className = 'pattern-swatch';
                btn.title = label;
                btn.style.background = hex;
                btn.onclick = () => { colorEl.value = hex; };
                swatches.appendChild(btn);
            });
        }
    })();

    if (imageRefreshBtn) imageRefreshBtn.onclick = loadImages;
    if (imageNewFolderBtn) {
        imageNewFolderBtn.onclick = () => {
            const name = window.prompt('文件夹名称');
            if (!name || !String(name).trim()) return;
            const path = joinImagePath(imageBrowsePath, String(name).trim());
            fetch('/images/folder', {
                method: 'POST',
                headers: { 'Content-Type': 'application/json' },
                body: JSON.stringify({ path })
            })
                .then(res => res.json())
                .then(data => {
                    if (data.success) loadImages();
                    else alert('新建文件夹失败: ' + (data.error || '未知错误'));
                })
                .catch(err => alert('新建文件夹失败: ' + err));
        };
    }
    if (imageUploadBtn) imageUploadBtn.onclick = () => {
        if (imageUploading) return;
        imageUploadInput.click();
    };
    if (imageUploadInput) {
        imageUploadInput.onchange = () => {
            const files = Array.from(imageUploadInput.files || []);
            if (!files.length) return;
            uploadImageFiles(files);
        };
    }

    const wsSearchPanel = document.getElementById('ws-search-panel');
    const wsSearchInput = document.getElementById('ws-search-input');
    const wsSearchResults = document.getElementById('ws-search-results');
    const wsSearchStatus = document.getElementById('ws-search-status');
    const wsSearchGlobal = document.getElementById('ws-search-global');
    let wsSearchTimer = null;
    let wsSearchSeq = 0;

    function openWorkspaceSearch() {
        if (!wsSearchPanel) return;
        wsSearchPanel.classList.remove('is-hidden');
        if (wsSearchInput) {
            wsSearchInput.focus();
            wsSearchInput.select();
        }
        if (wsSearchInput && wsSearchInput.value.trim()) runWorkspaceSearch();
    }

    function closeWorkspaceSearch() {
        if (wsSearchPanel) wsSearchPanel.classList.add('is-hidden');
        if (editor && editor.focus) editor.focus();
    }

    function runWorkspaceSearch() {
        const q = wsSearchInput ? wsSearchInput.value.trim() : '';
        if (!q) {
            if (wsSearchResults) wsSearchResults.innerHTML = '';
            if (wsSearchStatus) wsSearchStatus.textContent = '';
            return;
        }
        const seq = ++wsSearchSeq;
        if (wsSearchStatus) wsSearchStatus.textContent = '搜索中…';
        fetch('/files/search', {
            method: 'POST',
            headers: { 'Content-Type': 'application/json' },
            body: JSON.stringify({
                query: q,
                include_global: !!(wsSearchGlobal && wsSearchGlobal.checked)
            })
        })
            .then((r) => r.json())
            .then((data) => {
                if (seq !== wsSearchSeq) return;
                if (!data.success && data.error) {
                    if (wsSearchStatus) wsSearchStatus.textContent = data.error;
                    return;
                }
                const hits = data.matches || [];
                if (wsSearchStatus) {
                    wsSearchStatus.textContent = hits.length
                        ? (`${hits.length} 处` + (data.truncated ? '（已截断）' : ''))
                        : '无匹配';
                }
                if (!wsSearchResults) return;
                wsSearchResults.innerHTML = '';
                hits.forEach((hit) => {
                    const btn = document.createElement('button');
                    btn.type = 'button';
                    btn.className = 'ws-search-hit';
                    btn.title = hit.path + ':' + hit.line;
                    const pathEl = document.createElement('div');
                    pathEl.className = 'ws-search-hit-path';
                    pathEl.textContent = hit.path + ':' + hit.line;
                    const textEl = document.createElement('div');
                    textEl.className = 'ws-search-hit-text';
                    textEl.textContent = hit.text || '';
                    btn.appendChild(pathEl);
                    btn.appendChild(textEl);
                    btn.onclick = () => loadFile(hit.path, { line: hit.line });
                    wsSearchResults.appendChild(btn);
                });
            })
            .catch((err) => {
                if (seq !== wsSearchSeq) return;
                if (wsSearchStatus) wsSearchStatus.textContent = String(err);
            });
    }

    const wsSearchBtn = document.getElementById('ws-search-btn');
    if (wsSearchBtn) wsSearchBtn.onclick = openWorkspaceSearch;
    const wsSearchClose = document.getElementById('ws-search-close');
    if (wsSearchClose) wsSearchClose.onclick = closeWorkspaceSearch;
    if (wsSearchInput) {
        wsSearchInput.addEventListener('input', () => {
            clearTimeout(wsSearchTimer);
            wsSearchTimer = setTimeout(runWorkspaceSearch, 280);
        });
        wsSearchInput.addEventListener('keydown', (e) => {
            if (e.key === 'Escape') {
                e.preventDefault();
                closeWorkspaceSearch();
            } else if (e.key === 'Enter') {
                e.preventDefault();
                runWorkspaceSearch();
            }
        });
    }
    if (wsSearchGlobal) wsSearchGlobal.addEventListener('change', runWorkspaceSearch);

    document.addEventListener('keydown', (e) => {
        if (!(e.ctrlKey || e.metaKey) || !e.shiftKey) return;
        if (e.key !== 'F' && e.key !== 'f') return;
        if (e.target && (e.target.tagName === 'INPUT' || e.target.tagName === 'TEXTAREA')
            && e.target.id !== 'ws-search-input' && e.target.id !== 'lua-code') {
            return;
        }
        e.preventDefault();
        openWorkspaceSearch();
    });

    if (window.GCV5LuaIntel && editor && typeof editor.on === 'function') {
        GCV5LuaIntel.attach(editor, {
            openFile: function (path) { loadFile(path); },
            openSearch: openWorkspaceSearch
        });
    }

    loadFileList();
    loadImages();
    bindConfigEvents(); // Bind events to config inputs

    // Initial load of config.lua to populate UI
    console.log('Fetching initial config.lua...');
    fetch('/files/init_code/config.lua')
        .then(res => res.json())
        .then(data => {
            if (data.content) {
                console.log('Config loaded, populating UI...');
                populateInputsFromConfig(data.content);
                fillPatternSizeFromTiming();
            } else {
                console.log('No content in config.lua');
            }
        })
        .catch(err => console.log('No existing config.lua found or error fetching:', err));

    fetch('/status').then(r => r.json()).then(data => {
        const badge = document.getElementById('hal-mode-badge');
        if (badge) badge.textContent = `MODE: ${data.hal_mode.toUpperCase()}`;
        const notice = document.getElementById('root-status');
        if (notice) {
            const mock = data.is_root === false || String(data.hal_mode || '').toLowerCase() === 'mock';
            notice.classList.toggle('is-visible', mock);
        }

        // Sync Lua run/stop buttons based on current backend state
        if (data.lua_fg_running) setLuaSlotRunning('fg', true);
        if (data.lua_bg_running) setLuaSlotRunning('bg', true);
        if (data.lua_bg2_running) setLuaSlotRunning('bg2', true);
        if (data.lua_fg_running) {
            // Fetch missed logs (full history for this session)
            fetch('/execute/logs?mode=fg&full=true').then(r => r.json()).then(d => {
                if (d.logs) {
                    fgLogManager.clear();
                    d.logs.forEach(l => fgLogManager.addLog(l));
                }
            });
        }
        if (data.lua_bg_running) {
            fetch('/execute/logs?mode=bg&full=true').then(r => r.json()).then(d => {
                if (d.logs) {
                    bgLogManager.clear();
                    d.logs.forEach(l => bgLogManager.addLog(l));
                }
            });
        }
        if (data.lua_bg2_running) {
            fetch('/execute/logs?mode=bg2&full=true').then(r => r.json()).then(d => {
                if (d.logs) {
                    bg2LogManager.clear();
                    d.logs.forEach(l => bg2LogManager.addLog(l));
                }
            });
        }
    });
});
