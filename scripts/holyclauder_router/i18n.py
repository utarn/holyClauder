"""Shared English / Thai / Chinese translation catalog for router-owned UI chrome."""
from __future__ import annotations

import json

SUPPORTED_LANGS = ("en", "th", "zh")
DEFAULT_LANG = "en"

# Unified UI language key shared across Dashboard, Mission Control Strip,
# Files, Studio, and terminal chrome. The on-screen keyboard layout remains a
# separate Thai/English preference (`KEYBOARD_LANG_STORAGE_KEY`) so an English
# or Chinese interface can still type Thai.
UI_LANG_STORAGE_KEY = "holyclauder.lang"
KEYBOARD_LANG_STORAGE_KEY = "holyclauder.keyboard.lang"
THEME_STORAGE_KEY = "holyclauder.theme"
THEME_PREFERENCES = ("system", "light", "dark")

UI_STRINGS: dict[str, dict[str, str]] = {
    "en": {
        "page.dashboardTitle": "HolyClauder — Dashboard",
        "page.filesTitle": "HolyClauder — Files",
        "page.studioTitle": "HolyClauder — Studio",
        "nav.ariaLabel": "HolyClauder navigation",
        "nav.home": "Home",
        "nav.agent": "Agent",
        "nav.studio": "Studio",
        "nav.files": "Files",
        "nav.shell": "Shell",
        "nav.database": "Database",
        "nav.databaseTitle": "Open pgAdmin in a new tab",
        "nav.langSwitchToTh": "Switch interface and keyboard to Thai",
        "nav.langSwitchToEn": "Switch interface and keyboard to English",
        "nav.settings": "Settings",
        "nav.langLabel": "Interface language",
        "theme.ariaLabel": "Interface theme",
        "theme.system": "System",
        "theme.light": "Light",
        "theme.dark": "Dark",
        "nav.keyboardShow": "Show on-screen keyboard",
        "nav.keyboardHide": "Hide on-screen keyboard",
        "nav.upload": "Upload",
        "nav.uploadTitle": "Attach image or file",
        "upload.dropTitle": "Drop files to upload",
        "upload.dropHintClaude": (
            "Files save to /workspace/.uploads/ and insert as @path in Claude"
        ),
        "upload.dropHintShell": (
            "Files save to /workspace/.uploads/ and paste into shell"
        ),
        "upload.uploading": "Uploading...",
        "upload.uploadedMedia": "Attached to claude",
        "upload.uploadedFile": "Inserted path",
        "upload.uploadedShell": "Saved to /workspace/.uploads/",
        "upload.copyPath": "Copy path",
        "upload.copied": "Copied!",
        "upload.reinsert": "Re-insert",
        "upload.reinserted": "Inserted!",
        "upload.dismiss": "Dismiss",
        "upload.errorGeneric": "Upload failed",
        "upload.errorTooLarge": (
            "File too large (max 25 MiB per file, 50 MiB total)"
        ),
        "upload.errorAuth": "Authentication required — refresh and sign in again",
        "upload.errorCsrf": (
            "Upload blocked by security check — refresh the page and retry"
        ),
        "upload.errorNetwork": "Network error while uploading",
        "hero.title": "Ready to vibe code?",
        "hero.subtitle": (
            "Describe your app to claude, preview it live, and undo mistakes in one click."
        ),
        "hero.startCoding": "Start Coding (/claude)",
        "hero.openStudio": "Open Split Studio (/studio)",
        "hero.openFiles": "Browse Files",
        "hero.openShell": "Open Shell",
        "hero.openDatabase": "Database UI",
        "checklist.title": "First-Run Status Checklist",
        "checklist.summaryDefault": "Getting started",
        "checklist.summaryReady": "All required checks ready",
        "checklist.summaryNeedsSetup": "Setup needed",
        "checklist.summaryChecking": "Checking services...",
        "checklist.summaryError": "Status check unavailable",
        "checklist.hide": "Hide",
        "checklist.show": "Show",
        "checklist.recheck": "Recheck",
        "checklist.rechecking": "Checking...",
        "checklist.copy": "Copy",
        "checklist.copied": "Copied!",
        "checklist.requiredTag": "Required",
        "checklist.optionalTag": "Optional",
        "checklist.loadError": (
            "Could not load /api/status. Click Recheck to try again."
        ),
        "checklist.claudeTitle": "Claude Code (claude) — Sign in to start coding",
        "checklist.claudeHint": (
            "Open /claude to sign in with Claude Code, or configure an Anthropic API token."
        ),
        "checklist.claudeAction": "Open /claude",
        "checklist.gitTitle": "Git Identity & Shell — Optional personal commit author",
        "checklist.gitHint": (
            "Open /shell anytime to run commands or set your own Git name and email."
        ),
        "checklist.gitAction": "Open /shell",
        "checklist.dbTitle": "PostgreSQL & pgAdmin — Built-in database ready",
        "checklist.dbHint": (
            "Inspect tables and run SQL queries in pgAdmin without exposing extra ports."
        ),
        "checklist.dbAction": "Open /database",
        "checklist.item.claude.name": "Claude Code (claude)",
        "checklist.item.claude.okOauth": "Claude Code OAuth token is configured.",
        "checklist.item.claude.okApiKey": "Anthropic API token is configured.",
        "checklist.item.claude.missing": (
            "Not configured yet. Open /claude to sign in with Claude Code, or set "
            "ANTHROPIC_AUTH_TOKEN or ANTHROPIC_API_KEY."
        ),
        "checklist.item.claude.placeholder": (
            "The configured Claude credential is still a placeholder. Replace it with a real "
            "Anthropic token, or sign in again at /claude."
        ),
        "checklist.item.claude.unreadable": (
            "Claude credential settings are unreadable. Check ~/.claude/settings.json or "
            "~/.claude/.credentials.json in /shell, then reopen /claude."
        ),
        "checklist.item.postgres.name": "Companion PostgreSQL",
        "checklist.item.postgres.ok": (
            "Accepting connections and ready for your apps and pgAdmin."
        ),
        "checklist.item.postgres.unconfigured": (
            "Not configured (PGHOST and DATABASE_URL are unset). Start the Core stack with PostgreSQL if your app needs a database."
        ),
        "checklist.item.postgres.starting": (
            "PostgreSQL is still starting up. Wait a few seconds and click Recheck."
        ),
        "checklist.item.postgres.unreachable": (
            "Cannot reach PostgreSQL. Confirm the companion postgres service is running in Docker Compose."
        ),
        "checklist.item.postgres.timeout": (
            "PostgreSQL health check timed out. Check container health or click Recheck."
        ),
        "checklist.item.postgres.misconfigured": (
            "PostgreSQL connection settings (PGHOST, PGPORT, or DATABASE_URL) look invalid."
        ),
        "checklist.item.gh.name": "GitHub CLI (gh)",
        "checklist.item.gh.okEnv": "Authenticated via environment token.",
        "checklist.item.gh.okHosts": "Authenticated offline via hosts.yml.",
        "checklist.item.gh.keyring": (
            "Account found in hosts.yml, but its token is in a host desktop keyring that "
            "cannot be read inside this container. Run gh auth login in /shell."
        ),
        "checklist.item.gh.missing": (
            "Optional: sign in to push repositories or create pull requests from /shell."
        ),
        "checklist.item.gh.corrupted": (
            "gh hosts.yml is unreadable or invalid YAML. Run gh auth login in /shell to recreate it."
        ),
        "checklist.item.git.name": "Git Identity",
        "checklist.item.git.ok": "Persisted commit author identity configured.",
        "checklist.item.git.ephemeral": (
            "Identity works right now, but is stored outside ~/.config/git/config and will "
            "reset on container recreate. Save it to the persisted config in /shell."
        ),
        "checklist.item.git.placeholder": (
            "Using the default placeholder identity (HolyClauder User). Set your real name "
            "and email in the persisted Git config so commits survive container rebuilds."
        ),
        "checklist.item.git.missing": (
            "Git user.name or user.email is not set yet. Set both in the persisted Git config before committing."
        ),
        "checklist.item.git.error": (
            "Could not read Git configuration. Inspect your config in /shell."
        ),
        "checklist.item.docker.name": "Docker Socket",
        "checklist.item.docker.ok": "Docker daemon socket is reachable.",
        "checklist.item.docker.unmounted": (
            "Docker socket is not mounted (optional). In-container dev servers and previews still work normally."
        ),
        "checklist.item.docker.permDenied": (
            "Docker socket is mounted, but permission was denied. Check socket group access or container startup logs."
        ),
        "checklist.item.docker.external": (
            "External DOCKER_HOST is configured (not probed locally)."
        ),
        "checklist.item.docker.unreachable": (
            "Docker socket is present, but the daemon did not respond to /_ping."
        ),
        "checklist.item.genericError": (
            "This check returned an unexpected error. Click Recheck to retry."
        ),
        "apps.title": "Running Apps",
        "apps.badgeReady": "Preview ready",
        "apps.countOne": "1 running",
        "apps.countMany": "{n} running",
        "apps.refresh": "Refresh",
        "apps.refreshing": "Refreshing...",
        "apps.emptyTitle": "No running web apps detected yet",
        "apps.emptyBody": (
            "Ask claude to start a dev server or Docker app. Active web ports will appear "
            "here with one-click Preview and Studio links."
        ),
        "apps.startClaude": "Start Coding (/claude)",
        "apps.emptyAction": "Open Studio",
        "apps.studio": "Studio",
        "apps.preview": "Preview",
        "apps.open": "Open",
        "apps.openDirectTitle": "Open directly on local host in a new tab",
        "apps.sourceContainer": "In-container",
        "apps.sourceDocker": "Docker sibling",
        "apps.loadError": "Could not load running apps from /api/apps.",
        "apps.retry": "Retry",
        "apps.browser": "Remote browser",
        "apps.browserTitle": "Open this app in the remote browser",
        "browser.open": "Open remote browser",
        "browser.openTitle": "Open the authenticated remote browser in a new tab",
        "browser.disabled": "Remote browser disabled",
        "browser.disabledTitle": (
            "Remote browser is disabled. Set HOLYCLAUDER_BROWSER_ENABLED=1 "
            "and restart the stack."
        ),
        "browser.pickerTitle": "Remote browser — Open an app",
        "browser.pickerSubtitle": (
            "Pick a running app or type any URL in the address bar."
        ),
        "browser.pickerAddressLabel": "Address",
        "browser.pickerAddressPlaceholder": "https://example.com",
        "browser.pickerAddressInvalid": (
            "Enter an http:// or https:// URL, or a host:port such as "
            "localhost:5173."
        ),
        "browser.pickerGo": "Go",
        "browser.pickerRefresh": "Refresh",
        "browser.pickerEmpty": "No running apps detected yet.",
        "browser.pickerEmptyHint": (
            "Start a dev server in the terminal or run a sibling container, "
            "then refresh."
        ),
        "browser.pickerError": "Could not load running apps.",
        "browser.pickerOpen": "Open",
        "browser.pickerSourceContainer": "In-container · localhost",
        "browser.pickerSourceHost": "Host gateway",
        "browser.pickerSourceSibling": "Sibling container",
        "browser.pickerLangLabel": "Language",
        "projects.title": "Workspace Projects & Time Machine",
        "projects.badgeReady": "/workspace",
        "projects.emptyTitle": "Your projects and checkpoints live here",
        "projects.emptyBody": (
            "Create a project in /workspace using claude or the shell, or upload files "
            "through the Files browser to start building."
        ),
        "projects.browseFiles": "Open Files",
        "projects.openFiles": "Files",
        "projects.save": "Save",
        "projects.saveCheckpoint": "Save Checkpoint",
        "projects.saving": "Saving...",
        "projects.undo": "Undo",
        "projects.undoing": "Undoing...",
        "projects.redo": "Redo",
        "projects.redoing": "Redoing...",
        "projects.notePlaceholder": "Optional note (e.g. Working login)",
        "projects.timelineShow": "Timeline",
        "projects.timelineHide": "Hide timeline",
        "projects.timelineLoading": "Loading checkpoints...",
        "projects.timelineEmpty": "No saved checkpoints yet.",
        "projects.timelineError": "Could not load checkpoint timeline.",
        "projects.restorePoint": "Restore this point",
        "projects.restoring": "Restoring...",
        "projects.currentPoint": "Current",
        "projects.statusUntracked": "Not tracked yet",
        "projects.statusAllSaved": "All saved",
        "projects.statusUnsaved": "Unsaved changes",
        "projects.checkpointOne": "1 checkpoint",
        "projects.checkpointMany": "{n} checkpoints",
        "projects.latestLabel": "Latest:",
        "projects.env": ".env",
        "projects.envTitle": "Open .env in masked editor",
        "projects.envExampleTitle": "Create .env from .env.example",
        "projects.zip": "ZIP",
        "projects.downloadZip": "Download ZIP",
        "projects.downloadZipTitle": (
            "Download clean project ZIP (excludes node_modules, .git, caches, .uploads, .env, and private keys by default)"
        ),
        "projects.includeEnv": "Include .env & keys",
        "projects.includeEnvTitle": (
            "Opt in to include .env and private key (*.pem, *.key) files in the ZIP archive"
        ),
        "projects.refresh": "Refresh",
        "projects.loadError": "Could not load projects from /workspace.",
        "projects.retry": "Retry",
        "projects.feedbackSaved": "Checkpoint saved.",
        "projects.feedbackNoChanges": "Already up to date — no new changes to save.",
        "projects.feedbackUndone": "Restored previous state. Click Redo if you want it back.",
        "projects.feedbackAlreadyTarget": "Already at that checkpoint.",
        "projects.feedbackRedone": "Restored your pre-undo work.",
        "projects.feedbackError": "Action failed. Please try again.",
        "projects.feedbackSecretsProtected": "Secret files were automatically protected from Git.",
        "files.title": "Workspace Files",
        "files.subtitle": "Browse /workspace, upload files, and edit configs or .env secrets safely.",
        "files.uploadsShortcut": ".uploads",
        "files.uploadsShortcutTitle": "Open /workspace/.uploads",
        "files.downloadsShortcut": ".downloads",
        "files.downloadsShortcutTitle": "Open /workspace/.downloads (remote browser downloads)",
        "files.upload": "Upload",
        "files.uploadTitle": "Upload files to this folder (max 25 MiB/file, 50 MiB/request)",
        "files.newFolder": "New Folder",
        "files.newFile": "New File",
        "files.showHidden": "Show Hidden",
        "files.refresh": "Refresh",
        "files.downloadZip": "Download ZIP",
        "files.downloadZipTitle": (
            "Download this folder as a clean ZIP (excludes node_modules, .git, caches, .uploads, .env, and private keys by default)"
        ),
        "files.includeEnv": "Include .env & keys",
        "files.includeEnvTitle": (
            "Opt in to include .env and private key (*.pem, *.key) files in the ZIP archive"
        ),
        "files.actionZip": "ZIP",
        "files.actionZipTitle": "Download folder as ZIP",
        "files.upDir": "Up one folder",
        "files.editEnv": "Edit .env",
        "files.createEnvFromExample": "Create .env from .env.example",
        "files.envQuickHint": "Manage API keys safely in masked view",
        "files.envExampleHint": "Found .env.example — create a private .env (0600) in one click",
        "files.emptyDir": "This folder is empty.",
        "files.loading": "Loading...",
        "files.dropHint": "Drop files here to upload to this folder",
        "files.colName": "Name",
        "files.colSize": "Size",
        "files.colActions": "Actions",
        "files.actionOpen": "Open",
        "files.actionDownload": "Download",
        "files.actionRename": "Rename",
        "files.actionDelete": "Delete",
        "files.editorEmptyTitle": "No file selected",
        "files.editorEmptyBody": (
            "Choose a file on the left to inspect or edit plain text (up to 1 MiB), "
            "or open a .env file to configure API keys with masked values."
        ),
        "files.save": "Save",
        "files.saving": "Saving...",
        "files.saved": "Saved",
        "files.revert": "Revert",
        "files.close": "Close",
        "files.unsaved": "Unsaved changes",
        "files.lines": "lines",
        "files.modeMasked": "Masked Key-Value",
        "files.modeRaw": "Raw Text",
        "files.revealAll": "Reveal all",
        "files.hideAll": "Hide all",
        "files.reveal": "Reveal",
        "files.hide": "Hide",
        "files.addVar": "Add variable",
        "files.removeVar": "Remove",
        "files.keyPlaceholder": "KEY_NAME",
        "files.valuePlaceholder": "Secret value",
        "files.maskedNotice": (
            "Values are masked by default for safe screen-sharing."
        ),
        "files.envEmptyKv": "No key-value entries yet. Click Add variable or switch to Raw Text.",
        "files.gitignoreWarningTitle": "Security warning: this .env file is not ignored by Git!",
        "files.gitignoreWarningBody": (
            "If you commit now, your API keys or secrets could be pushed to GitHub."
        ),
        "files.gitignoreTrackedNote": (
            "Note: this file is already tracked by Git. Adding to .gitignore stops future untracked files; run git rm --cached in /shell to untrack it."
        ),
        "files.gitignoreFixBtn": "Add .env to .gitignore",
        "files.gitignoreFixing": "Adding...",
        "files.gitignoreFixed": "Added to .gitignore — Git now ignores this file.",
        "files.fallbackBinaryTitle": "Binary or non-UTF-8 file",
        "files.fallbackBinaryBody": (
            "This file contains binary data and cannot be edited as plain text."
        ),
        "files.fallbackLargeTitle": "File exceeds 1 MiB editor limit",
        "files.fallbackLargeBody": (
            "Files larger than 1 MiB cannot be opened in the browser editor. Download the file instead."
        ),
        "files.fallbackDownload": "Download file",
        "files.modalCancel": "Cancel",
        "files.modalConfirm": "Confirm",
        "files.modalDeleteTitle": "Confirm delete",
        "files.modalDeleteBodyFile": "Permanently delete this file? This cannot be undone.",
        "files.modalDeleteBodyDir": "Permanently delete this folder and everything inside it? This cannot be undone.",
        "files.modalDeleteBtn": "Delete permanently",
        "files.modalNewFolderTitle": "Create new folder",
        "files.modalNewFolderPlaceholder": "Folder name",
        "files.modalNewFolderBtn": "Create folder",
        "files.modalNewFileTitle": "Create new file",
        "files.modalNewFilePlaceholder": "File name (e.g. .env or notes.md)",
        "files.modalNewFileBtn": "Create file",
        "files.modalRenameTitle": "Rename item",
        "files.modalRenamePlaceholder": "New name",
        "files.modalRenameBtn": "Rename",
        "files.modalUnsavedTitle": "Unsaved changes",
        "files.modalUnsavedBody": "You have unsaved changes. Discard them and continue?",
        "files.modalDiscardBtn": "Discard changes",
        "files.statusUploaded": "Uploaded",
        "files.statusCreatedFolder": "Folder created",
        "files.statusCreatedEnv": "Created .env (0600) from .env.example",
        "files.statusRenamed": "Renamed",
        "files.statusDeleted": "Deleted",
        "files.errorGeneric": "Operation failed",
        "files.errorNetwork": "Network error — please try again",
        "studio.agentPaneAria": "Agent terminal",
        "studio.previewPaneAria": "Live app preview",
        "studio.agentFrameTitle": "Claude Code Agent (claude)",
        "studio.previewFrameTitle": "Live application preview",
        "studio.splitterAria": "Resize Agent and Preview panes",
        "studio.mobileTabsAria": "Switch between Agent and Preview",
        "studio.tabAgent": "Agent",
        "studio.tabPreview": "Preview",
        "studio.selectAppAria": "Select running app",
        "studio.noAppsOption": "No running apps",
        "studio.deepLinkOption": "Port {port} (starting or custom)",
        "studio.refresh": "Refresh",
        "studio.refreshing": "Refreshing...",
        "studio.refreshTitle": "Refresh running apps list",
        "studio.pathAria": "Preview path",
        "studio.pathPlaceholder": "/path?query",
        "studio.reload": "Reload",
        "studio.reloadTitle": "Reload preview",
        "studio.viewportAria": "Preview viewport size",
        "studio.viewportDesktop": "Desktop",
        "studio.viewportMobile": "Mobile",
        "studio.viewportDesktopTitle": "Full-width desktop preview",
        "studio.viewportMobileTitle": "Mobile preview frame (390×844)",
        "studio.openPreview": "Open Preview",
        "studio.openPreviewTitle": "Open proxied preview in a new tab",
        "studio.openDirect": "Open Direct",
        "studio.openDirectTitle": "Open directly on local host (http://127.0.0.1:<port>) in a new tab",
        "studio.openBrowser": "Remote browser",
        "studio.openBrowserTitle": "Open the authenticated remote browser in a new tab",
        "studio.emptyTitle": "No running app to preview yet",
        "studio.emptyBody": (
            "Ask claude on the left to start your dev server, then click Refresh "
            "to inspect your app live here."
        ),
        "studio.emptyRefresh": "Refresh Apps",
        "studio.emptyDashboard": "Back to Dashboard",
        "studio.loadError": (
            "Could not load running apps from /api/apps. Click Refresh to retry."
        ),
    },
    "th": {
        "page.dashboardTitle": "HolyClauder — แดชบอร์ด",
        "page.filesTitle": "HolyClauder — จัดการไฟล์",
        "page.studioTitle": "HolyClauder — สตูดิโอ",
        "nav.ariaLabel": "แถบนำทาง HolyClauder",
        "nav.home": "หน้าหลัก",
        "nav.agent": "เอเจนต์",
        "nav.studio": "สตูดิโอ",
        "nav.files": "ไฟล์",
        "nav.shell": "เทอร์มินัล",
        "nav.database": "ฐานข้อมูล",
        "nav.databaseTitle": "เปิด pgAdmin ในแท็บใหม่",
        "nav.langSwitchToTh": "สลับภาษาและคีย์บอร์ดเป็นภาษาไทย",
        "nav.langSwitchToEn": "สลับภาษาและคีย์บอร์ดเป็นภาษาอังกฤษ",
        "nav.settings": "ตั้งค่า",
        "nav.langLabel": "ภาษาของหน้าจอ",
        "theme.ariaLabel": "ธีมของหน้าจอ",
        "theme.system": "ตามระบบ",
        "theme.light": "สว่าง",
        "theme.dark": "มืด",
        "nav.keyboardShow": "แสดงคีย์บอร์ดบนหน้าจอ",
        "nav.keyboardHide": "ซ่อนคีย์บอร์ดบนหน้าจอ",
        "nav.upload": "แนบไฟล์",
        "nav.uploadTitle": "แนบรูปภาพหรือไฟล์",
        "upload.dropTitle": "วางไฟล์เพื่ออัปโหลด",
        "upload.dropHintClaude": (
            "ไฟล์จะถูกบันทึกที่ /workspace/.uploads/ และแทรกเป็น @path ใน Claude"
        ),
        "upload.dropHintShell": (
            "บันทึกไฟล์ที่ /workspace/.uploads/ และวางพาธลงเทอร์มินัล"
        ),
        "upload.uploading": "กำลังอัปโหลด...",
        "upload.uploadedMedia": "แนบไฟล์เข้า claude แล้ว",
        "upload.uploadedFile": "แทรกพาธไฟล์แล้ว",
        "upload.uploadedShell": "บันทึกไฟล์ที่ /workspace/.uploads/ แล้ว",
        "upload.copyPath": "คัดลอกพาธ",
        "upload.copied": "คัดลอกแล้ว",
        "upload.reinsert": "แทรกอีกครั้ง",
        "upload.reinserted": "แทรกแล้ว",
        "upload.dismiss": "ปิด",
        "upload.errorGeneric": "อัปโหลดไม่สำเร็จ",
        "upload.errorTooLarge": (
            "ไฟล์ใหญ่เกินกำหนด (สูงสุด 25 MiB ต่อไฟล์, รวม 50 MiB)"
        ),
        "upload.errorAuth": "ต้องยืนยันตัวตนใหม่ กรุณารีเฟรชหน้าแล้วล็อกอินอีกครั้ง",
        "upload.errorCsrf": (
            "การอัปโหลดถูกบล็อกโดยระบบความปลอดภัย กรุณารีเฟรชแล้วลองใหม่"
        ),
        "upload.errorNetwork": "เกิดข้อผิดพลาดเครือข่ายระหว่างอัปโหลด",
        "hero.title": "พร้อมเริ่ม Vibe Code แล้วหรือยัง?",
        "hero.subtitle": (
            "พิมพ์บอก claude ให้สร้างแอป ดูตัวอย่างสด และกดย้อนกลับได้ในคลิกเดียว"
        ),
        "hero.startCoding": "เริ่มคุยกับ AI (/claude)",
        "hero.openStudio": "เปิดหน้าจอคู่ (/studio)",
        "hero.openFiles": "จัดการไฟล์",
        "hero.openShell": "เปิดเทอร์มินัล",
        "hero.openDatabase": "จัดการฐานข้อมูล",
        "checklist.title": "เช็กลิสต์เริ่มต้นใช้งาน",
        "checklist.summaryDefault": "ขั้นตอนเริ่มต้น",
        "checklist.summaryReady": "บริการหลักพร้อมใช้งานแล้ว",
        "checklist.summaryNeedsSetup": "ต้องตั้งค่าก่อนเริ่ม",
        "checklist.summaryChecking": "กำลังตรวจสอบบริการ...",
        "checklist.summaryError": "ตรวจสอบสถานะไม่สำเร็จ",
        "checklist.hide": "ซ่อน",
        "checklist.show": "แสดง",
        "checklist.recheck": "ตรวจสอบอีกครั้ง",
        "checklist.rechecking": "กำลังตรวจสอบ...",
        "checklist.copy": "คัดลอก",
        "checklist.copied": "คัดลอกแล้ว",
        "checklist.requiredTag": "จำเป็น",
        "checklist.optionalTag": "ไม่บังคับ",
        "checklist.loadError": (
            "ไม่สามารถโหลด /api/status ได้ กดตรวจสอบอีกครั้งเพื่อลองใหม่"
        ),
        "checklist.claudeTitle": "Claude Code (claude) — ล็อกอินเพื่อเริ่มเขียนโค้ด",
        "checklist.claudeHint": (
            "เปิด /claude เพื่อล็อกอินด้วย Claude Code หรือตั้งค่า Anthropic API token"
        ),
        "checklist.claudeAction": "เปิด /claude",
        "checklist.gitTitle": "ชื่อผู้ใช้ Git และเทอร์มินัล — ตั้งชื่อผู้บันทึกโค้ดได้ตามต้องการ",
        "checklist.gitHint": (
            "เปิด /shell ได้ทุกเมื่อเพื่อรันคำสั่งหรือตั้งชื่อและอีเมล Git ของคุณ"
        ),
        "checklist.gitAction": "เปิด /shell",
        "checklist.dbTitle": "PostgreSQL และ pgAdmin — ฐานข้อมูลพร้อมใช้งานในตัว",
        "checklist.dbHint": (
            "ดูตารางและรันคำสั่ง SQL ใน pgAdmin ได้ทันทีโดยไม่ต้องเปิดพอร์ตเพิ่ม"
        ),
        "checklist.dbAction": "เปิด /database",
        "checklist.item.claude.name": "Claude Code (claude)",
        "checklist.item.claude.okOauth": "ตั้งค่าโทเคน OAuth ของ Claude Code แล้ว",
        "checklist.item.claude.okApiKey": "ตั้งค่า Anthropic API token แล้ว",
        "checklist.item.claude.missing": (
            "ยังไม่ได้ตั้งค่า เปิด /claude เพื่อล็อกอินด้วย Claude Code "
            "หรือตั้งค่า ANTHROPIC_AUTH_TOKEN หรือ ANTHROPIC_API_KEY"
        ),
        "checklist.item.claude.placeholder": (
            "ข้อมูลรับรอง Claude ที่ตั้งค่าไว้ยังเป็นค่าตัวอย่าง กรุณาเปลี่ยนเป็นโทเคน Anthropic จริง "
            "หรือล็อกอินใหม่ที่ /claude"
        ),
        "checklist.item.claude.unreadable": (
            "อ่านไฟล์ตั้งค่าข้อมูลรับรอง Claude ไม่ได้ ตรวจสอบ ~/.claude/settings.json "
            "หรือ ~/.claude/.credentials.json ใน /shell แล้วเปิด /claude ใหม่"
        ),
        "checklist.item.postgres.name": "ฐานข้อมูล PostgreSQL",
        "checklist.item.postgres.ok": (
            "พร้อมรับการเชื่อมต่อสำหรับแอปของคุณและ pgAdmin แล้ว"
        ),
        "checklist.item.postgres.unconfigured": (
            "ยังไม่ได้ตั้งค่า (ไม่ได้กำหนด PGHOST และ DATABASE_URL) เริ่มใช้งาน Core stack พร้อม PostgreSQL หากแอปต้องใช้ฐานข้อมูล"
        ),
        "checklist.item.postgres.starting": (
            "PostgreSQL กำลังเริ่มทำงาน รอสักครู่แล้วกดตรวจสอบอีกครั้ง"
        ),
        "checklist.item.postgres.unreachable": (
            "ไม่สามารถเชื่อมต่อ PostgreSQL ได้ ตรวจสอบว่าเซอร์วิส postgres ใน Docker Compose กำลังทำงานอยู่"
        ),
        "checklist.item.postgres.timeout": (
            "การตรวจสอบ PostgreSQL หมดเวลา ตรวจสอบสถานะคอนเทนเนอร์หรือกดตรวจสอบอีกครั้ง"
        ),
        "checklist.item.postgres.misconfigured": (
            "ค่าเชื่อมต่อ PostgreSQL (PGHOST, PGPORT หรือ DATABASE_URL) ไม่ถูกต้อง"
        ),
        "checklist.item.gh.name": "GitHub CLI (gh)",
        "checklist.item.gh.okEnv": "ยืนยันตัวตนผ่านตัวแปรสภาพแวดล้อมแล้ว",
        "checklist.item.gh.okHosts": "ยืนยันตัวตนแบบออฟไลน์ผ่าน hosts.yml แล้ว",
        "checklist.item.gh.keyring": (
            "พบบัญชีใน hosts.yml แต่โทเคนเก็บอยู่ใน keyring ของเครื่องโฮสต์ซึ่งคอนเทนเนอร์อ่านไม่ได้ "
            "กรุณารัน gh auth login ใน /shell"
        ),
        "checklist.item.gh.missing": (
            "ไม่บังคับ: ล็อกอินเพื่อ push โค้ดหรือสร้าง pull request จาก /shell"
        ),
        "checklist.item.gh.corrupted": (
            "ไฟล์ hosts.yml ของ gh อ่านไม่ได้หรือรูปแบบ YAML ไม่ถูกต้อง รัน gh auth login ใน /shell เพื่อสร้างใหม่"
        ),
        "checklist.item.git.name": "ชื่อผู้ใช้ Git",
        "checklist.item.git.ok": "ตั้งค่าชื่อและอีเมลผู้บันทึกโค้ดแบบถาวรแล้ว",
        "checklist.item.git.ephemeral": (
            "ใช้งานได้ในตอนนี้ แต่เก็บไว้นอก ~/.config/git/config และจะถูกรีเซ็ตเมื่อสร้างคอนเทนเนอร์ใหม่ "
            "แนะนำให้บันทึกลงไฟล์ถาวรใน /shell"
        ),
        "checklist.item.git.placeholder": (
            "กำลังใช้ค่าเริ่มต้นชั่วคราว (HolyClauder User) ตั้งชื่อและอีเมลจริงของคุณในไฟล์ Git config ถาวร "
            "เพื่อให้คงอยู่หลังสร้างคอนเทนเนอร์ใหม่"
        ),
        "checklist.item.git.missing": (
            "ยังไม่ได้ตั้งค่า user.name หรือ user.email ของ Git กรุณาตั้งค่าในไฟล์ Git config ถาวรก่อนทำการ commit"
        ),
        "checklist.item.git.error": (
            "ไม่สามารถอ่านการตั้งค่า Git ได้ ตรวจสอบไฟล์ตั้งค่าใน /shell"
        ),
        "checklist.item.docker.name": "Docker Socket",
        "checklist.item.docker.ok": "เชื่อมต่อ Docker daemon socket ได้แล้ว",
        "checklist.item.docker.unmounted": (
            "ไม่ได้เมานต์ Docker socket (ไม่บังคับ) เว็บแอปและพรีวิวภายในคอนเทนเนอร์ยังใช้งานได้ตามปกติ"
        ),
        "checklist.item.docker.permDenied": (
            "เมานต์ Docker socket แล้วแต่ไม่มีสิทธิ์เข้าถึง ตรวจสอบสิทธิ์กลุ่มของ socket หรือ log ตอนเริ่มคอนเทนเนอร์"
        ),
        "checklist.item.docker.external": (
            "กำลังใช้ DOCKER_HOST ภายนอก (ไม่ได้ตรวจสอบจากภายในคอนเทนเนอร์)"
        ),
        "checklist.item.docker.unreachable": (
            "พบ Docker socket แต่ daemon ไม่ตอบกลับ /_ping"
        ),
        "checklist.item.genericError": (
            "การตรวจสอบนี้เกิดข้อผิดพลาดที่ไม่คาดคิด กดตรวจสอบอีกครั้งเพื่อลองใหม่"
        ),
        "apps.title": "แอปที่กำลังรันอยู่",
        "apps.badgeReady": "พร้อมดูตัวอย่าง",
        "apps.countOne": "กำลังรัน 1 แอป",
        "apps.countMany": "กำลังรัน {n} แอป",
        "apps.refresh": "รีเฟรช",
        "apps.refreshing": "กำลังรีเฟรช...",
        "apps.emptyTitle": "ยังไม่พบเว็บแอปที่กำลังรันอยู่",
        "apps.emptyBody": (
            "สั่งให้ claude รัน dev server หรือแอป Docker แล้วลิงก์ดูตัวอย่างสดและสตูดิโอจะแสดงที่นี่"
        ),
        "apps.startClaude": "เริ่มเขียนโค้ด (/claude)",
        "apps.emptyAction": "เปิดสตูดิโอ",
        "apps.studio": "สตูดิโอ",
        "apps.preview": "ดูตัวอย่าง",
        "apps.open": "เปิดตรง",
        "apps.openDirectTitle": "เปิดตรงผ่านพอร์ตบนเครื่องในแท็บใหม่",
        "apps.sourceContainer": "ในคอนเทนเนอร์",
        "apps.sourceDocker": "Docker แยกคอนเทนเนอร์",
        "apps.loadError": "ไม่สามารถโหลดรายการแอปที่กำลังรันจาก /api/apps ได้",
        "apps.retry": "ลองใหม่",
        "apps.browser": "เบราว์เซอร์รีโมต",
        "apps.browserTitle": "เปิดแอปนี้ในเบราว์เซอร์รีโมต",
        "browser.open": "เปิดเบราว์เซอร์รีโมต",
        "browser.openTitle": "เปิดเบราว์เซอร์รีโมตที่ต้องยืนยันตัวตนในแท็บใหม่",
        "browser.disabled": "ปิดใช้งานเบราว์เซอร์รีโมต",
        "browser.disabledTitle": (
            "เบราว์เซอร์รีโมตถูกปิดใช้งาน ตั้งค่า HOLYCLAUDER_BROWSER_ENABLED=1 "
            "แล้วรีสตาร์ตสแตกใหม่"
        ),
        "browser.pickerTitle": "เบราว์เซอร์รีโมต — เปิดแอป",
        "browser.pickerSubtitle": "เลือกแอปที่กำลังรัน หรือพิมพ์ URL ใดก็ได้ในช่องที่อยู่",
        "browser.pickerAddressLabel": "ที่อยู่",
        "browser.pickerAddressPlaceholder": "https://example.com",
        "browser.pickerAddressInvalid": (
            "ป้อน URL แบบ http:// หรือ https:// หรือ host:port "
            "เช่น localhost:5173"
        ),
        "browser.pickerGo": "ไป",
        "browser.pickerRefresh": "รีเฟรช",
        "browser.pickerEmpty": "ยังไม่พบแอปที่กำลังรันอยู่",
        "browser.pickerEmptyHint": (
            "เริ่มเซิร์ฟเวอร์พัฒนาในเทอร์มินัลหรือรันคอนเทนเนอร์ข้างเคียง "
            "แล้วกดรีเฟรช"
        ),
        "browser.pickerError": "ไม่สามารถโหลดรายการแอปที่กำลังรันได้",
        "browser.pickerOpen": "เปิด",
        "browser.pickerSourceContainer": "ในคอนเทนเนอร์ · localhost",
        "browser.pickerSourceHost": "ผ่านโฮสต์เกตเวย์",
        "browser.pickerSourceSibling": "คอนเทนเนอร์ข้างเคียง",
        "browser.pickerLangLabel": "ภาษา",
        "projects.title": "โปรเจกต์ & ย้อนเวลา (Time Machine)",
        "projects.badgeReady": "/workspace",
        "projects.emptyTitle": "โปรเจกต์และจุดเซฟของคุณจะแสดงที่นี่",
        "projects.emptyBody": (
            "เริ่มสร้างโปรเจกต์ใน /workspace ด้วย claude หรือเทอร์มินัล หรืออัปโหลดไฟล์ผ่านหน้าจัดการไฟล์"
        ),
        "projects.browseFiles": "เปิดหน้าไฟล์",
        "projects.openFiles": "ไฟล์",
        "projects.save": "บันทึกจุดเซฟ",
        "projects.saveCheckpoint": "บันทึกจุดเซฟ",
        "projects.saving": "กำลังบันทึก...",
        "projects.undo": "ย้อนกลับ",
        "projects.undoing": "กำลังย้อนกลับ...",
        "projects.redo": "ทำซ้ำ",
        "projects.redoing": "กำลังกู้คืน...",
        "projects.notePlaceholder": "โน้ตเพิ่มเติม (ไม่บังคับ)",
        "projects.timelineShow": "ไทม์ไลน์",
        "projects.timelineHide": "ซ่อนไทม์ไลน์",
        "projects.timelineLoading": "กำลังโหลดประวัติจุดบันทึก...",
        "projects.timelineEmpty": "ยังไม่มีจุดบันทึก",
        "projects.timelineError": "ไม่สามารถโหลดไทม์ไลน์ได้",
        "projects.restorePoint": "ย้อนกลับจุดนี้",
        "projects.restoring": "กำลังย้อนกลับ...",
        "projects.currentPoint": "ปัจจุบัน",
        "projects.statusUntracked": "ยังไม่มีจุดบันทึก",
        "projects.statusAllSaved": "บันทึกแล้ว",
        "projects.statusUnsaved": "มีการแก้ไขที่ยังไม่บันทึก",
        "projects.checkpointOne": "1 จุดบันทึก",
        "projects.checkpointMany": "{n} จุดบันทึก",
        "projects.latestLabel": "ล่าสุด:",
        "projects.env": "แก้ .env",
        "projects.envTitle": "เปิดแก้ไข .env แบบซ่อนความลับ",
        "projects.envExampleTitle": "สร้างไฟล์ .env จาก .env.example",
        "projects.zip": "โหลด ZIP",
        "projects.downloadZip": "ดาวน์โหลด ZIP",
        "projects.downloadZipTitle": (
            "ดาวน์โหลดโปรเจกต์เป็น ZIP แบบสะอาด (ไม่รวม node_modules, .git, แคช, .uploads, .env และไฟล์คีย์ส่วนตัว โดยค่าเริ่มต้น)"
        ),
        "projects.includeEnv": "รวม .env และคีย์",
        "projects.includeEnvTitle": (
            "เลือกเพื่อรวมไฟล์ .env และไฟล์คีย์ส่วนตัว (*.pem, *.key) ไว้ในไฟล์ ZIP"
        ),
        "projects.refresh": "รีเฟรช",
        "projects.loadError": "ไม่สามารถโหลดรายการโปรเจกต์จาก /workspace ได้",
        "projects.retry": "ลองใหม่",
        "projects.feedbackSaved": "บันทึกจุดเซฟเรียบร้อยแล้ว",
        "projects.feedbackNoChanges": "ไม่มีการเปลี่ยนแปลงใหม่ให้บันทึก",
        "projects.feedbackUndone": "ย้อนกลับเรียบร้อยแล้ว กดทำซ้ำได้หากต้องการกู้คืน",
        "projects.feedbackAlreadyTarget": "อยู่ที่จุดบันทึกนี้แล้ว",
        "projects.feedbackRedone": "กู้คืนงานก่อนย้อนกลับเรียบร้อยแล้ว",
        "projects.feedbackError": "ดำเนินการไม่สำเร็จ กรุณาลองใหม่อีกครั้ง",
        "projects.feedbackSecretsProtected": "ป้องกันไฟล์ความลับไม่ให้ถูกเก็บใน Git อัตโนมัติแล้ว",
        "files.title": "ไฟล์ในเวิร์กสเปซ",
        "files.subtitle": "เปิดดู /workspace อัปโหลดไฟล์ และแก้ไขไฟล์ตั้งค่าหรือ .env อย่างปลอดภัย",
        "files.uploadsShortcut": ".uploads",
        "files.uploadsShortcutTitle": "เปิดโฟลเดอร์ /workspace/.uploads",
        "files.downloadsShortcut": ".downloads",
        "files.downloadsShortcutTitle": "เปิดโฟลเดอร์ /workspace/.downloads (ไฟล์ดาวน์โหลดจากเบราว์เซอร์ระยะไกล)",
        "files.upload": "อัปโหลด",
        "files.uploadTitle": "อัปโหลดไฟล์เข้าโฟลเดอร์นี้ (สูงสุด 25 MiB/ไฟล์, 50 MiB/ครั้ง)",
        "files.newFolder": "สร้างโฟลเดอร์",
        "files.newFile": "สร้างไฟล์",
        "files.showHidden": "แสดงไฟล์ซ่อน",
        "files.refresh": "รีเฟรช",
        "files.downloadZip": "ดาวน์โหลด ZIP",
        "files.downloadZipTitle": (
            "ดาวน์โหลดโฟลเดอร์นี้เป็น ZIP แบบสะอาด (ไม่รวม node_modules, .git, แคช, .uploads, .env และไฟล์คีย์ส่วนตัว โดยค่าเริ่มต้น)"
        ),
        "files.includeEnv": "รวม .env และคีย์",
        "files.includeEnvTitle": (
            "เลือกเพื่อรวมไฟล์ .env และไฟล์คีย์ส่วนตัว (*.pem, *.key) ไว้ในไฟล์ ZIP"
        ),
        "files.actionZip": "ZIP",
        "files.actionZipTitle": "ดาวน์โหลดโฟลเดอร์เป็น ZIP",
        "files.upDir": "ขึ้นโฟลเดอร์ก่อนหน้า",
        "files.editEnv": "แก้ไข .env",
        "files.createEnvFromExample": "สร้าง .env จาก .env.example",
        "files.envQuickHint": "จัดการ API key อย่างปลอดภัยด้วยโหมดซ่อนค่า",
        "files.envExampleHint": "พบไฟล์ .env.example — สร้างไฟล์ .env ส่วนตัว (สิทธิ์ 0600) ในคลิกเดียว",
        "files.emptyDir": "โฟลเดอร์นี้ยังว่างอยู่",
        "files.loading": "กำลังโหลด...",
        "files.dropHint": "วางไฟล์ที่นี่เพื่ออัปโหลดเข้าโฟลเดอร์นี้",
        "files.colName": "ชื่อ",
        "files.colSize": "ขนาด",
        "files.colActions": "การจัดการ",
        "files.actionOpen": "เปิด",
        "files.actionDownload": "ดาวน์โหลด",
        "files.actionRename": "เปลี่ยนชื่อ",
        "files.actionDelete": "ลบ",
        "files.editorEmptyTitle": "ยังไม่ได้เลือกไฟล์",
        "files.editorEmptyBody": (
            "เลือกไฟล์ทางซ้ายเพื่อดูหรือแก้ไขข้อความธรรมดา (ไม่เกิน 1 MiB) "
            "หรือเปิดไฟล์ .env เพื่อตั้งค่า API key โดยซ่อนค่าความลับไว้"
        ),
        "files.save": "บันทึก",
        "files.saving": "กำลังบันทึก...",
        "files.saved": "บันทึกแล้ว",
        "files.revert": "คืนค่าเดิม",
        "files.close": "ปิด",
        "files.unsaved": "มีการแก้ไขที่ยังไม่บันทึก",
        "files.lines": "บรรทัด",
        "files.modeMasked": "คีย์-ค่า (ซ่อนความลับ)",
        "files.modeRaw": "ข้อความดิบ",
        "files.revealAll": "แสดงทั้งหมด",
        "files.hideAll": "ซ่อนทั้งหมด",
        "files.reveal": "แสดง",
        "files.hide": "ซ่อน",
        "files.addVar": "เพิ่มตัวแปร",
        "files.removeVar": "ลบออก",
        "files.keyPlaceholder": "ชื่อตัวแปร",
        "files.valuePlaceholder": "ค่าความลับ",
        "files.maskedNotice": (
            "ซ่อนค่าความลับเป็นค่าเริ่มต้น เพื่อความปลอดภัยระหว่างแชร์หน้าจอ"
        ),
        "files.envEmptyKv": "ยังไม่มีรายการคีย์-ค่า กดเพิ่มตัวแปรหรือสลับไปโหมดข้อความดิบ",
        "files.gitignoreWarningTitle": "คำเตือนความปลอดภัย: ไฟล์ .env นี้ยังไม่ได้ถูกซ่อนใน .gitignore!",
        "files.gitignoreWarningBody": (
            "หากคุณ commit ตอนนี้ API key หรือรหัสลับอาจถูกส่งขึ้น GitHub โดยไม่ตั้งใจ"
        ),
        "files.gitignoreTrackedNote": (
            "หมายเหตุ: ไฟล์นี้ถูกติดตามใน Git อยู่แล้ว การเพิ่มลง .gitignore จะช่วยป้องกันไฟล์ใหม่ ให้รัน git rm --cached ใน /shell เพื่อเลิกติดตาม"
        ),
        "files.gitignoreFixBtn": "เพิ่ม .env ลง .gitignore",
        "files.gitignoreFixing": "กำลังเพิ่ม...",
        "files.gitignoreFixed": "เพิ่มลง .gitignore แล้ว — ตอนนี้ Git จะไม่ติดตามไฟล์นี้",
        "files.fallbackBinaryTitle": "ไฟล์ไบนารีหรือไม่ใช่ข้อความ UTF-8",
        "files.fallbackBinaryBody": (
            "ไฟล์นี้เป็นข้อมูลไบนารี ไม่สามารถเปิดแก้ไขเป็นข้อความธรรมดาได้"
        ),
        "files.fallbackLargeTitle": "ไฟล์ใหญ่เกินขีดจำกัด 1 MiB",
        "files.fallbackLargeBody": (
            "ไฟล์ที่มีขนาดเกิน 1 MiB ไม่สามารถแก้ไขในเบราว์เซอร์ได้ กรุณาดาวน์โหลดแทน"
        ),
        "files.fallbackDownload": "ดาวน์โหลดไฟล์",
        "files.modalCancel": "ยกเลิก",
        "files.modalConfirm": "ยืนยัน",
        "files.modalDeleteTitle": "ยืนยันการลบ",
        "files.modalDeleteBodyFile": "ลบไฟล์นี้ถาวรใช่หรือไม่? การกระทำนี้ไม่สามารถย้อนกลับได้",
        "files.modalDeleteBodyDir": "ลบโฟลเดอร์นี้และไฟล์ทั้งหมดข้างในถาวรใช่หรือไม่? การกระทำนี้ไม่สามารถย้อนกลับได้",
        "files.modalDeleteBtn": "ลบถาวร",
        "files.modalNewFolderTitle": "สร้างโฟลเดอร์ใหม่",
        "files.modalNewFolderPlaceholder": "ชื่อโฟลเดอร์",
        "files.modalNewFolderBtn": "สร้างโฟลเดอร์",
        "files.modalNewFileTitle": "สร้างไฟล์ใหม่",
        "files.modalNewFilePlaceholder": "ชื่อไฟล์ (เช่น .env หรือ notes.md)",
        "files.modalNewFileBtn": "สร้างไฟล์",
        "files.modalRenameTitle": "เปลี่ยนชื่อรายการ",
        "files.modalRenamePlaceholder": "ชื่อใหม่",
        "files.modalRenameBtn": "เปลี่ยนชื่อ",
        "files.modalUnsavedTitle": "มีการแก้ไขที่ยังไม่บันทึก",
        "files.modalUnsavedBody": "คุณมีการแก้ไขที่ยังไม่บันทึก ต้องการทิ้งการแก้ไขและทำต่อหรือไม่?",
        "files.modalDiscardBtn": "ทิ้งการแก้ไข",
        "files.statusUploaded": "อัปโหลดสำเร็จ",
        "files.statusCreatedFolder": "สร้างโฟลเดอร์แล้ว",
        "files.statusCreatedEnv": "สร้าง .env (0600) จาก .env.example แล้ว",
        "files.statusRenamed": "เปลี่ยนชื่อแล้ว",
        "files.statusDeleted": "ลบแล้ว",
        "files.errorGeneric": "ดำเนินการไม่สำเร็จ",
        "files.errorNetwork": "เกิดข้อผิดพลาดเครือข่าย กรุณาลองใหม่",
        "studio.agentPaneAria": "เทอร์มินัลเอเจนต์",
        "studio.previewPaneAria": "หน้าต่างดูตัวอย่างแอปสด",
        "studio.agentFrameTitle": "เอเจนต์ Claude Code (claude)",
        "studio.previewFrameTitle": "ดูตัวอย่างแอปพลิเคชันแบบสด",
        "studio.splitterAria": "ปรับขนาดหน้าต่างเอเจนต์และดูตัวอย่างสด",
        "studio.mobileTabsAria": "สลับระหว่างหน้าต่างเอเจนต์และดูตัวอย่าง",
        "studio.tabAgent": "เอเจนต์",
        "studio.tabPreview": "ดูตัวอย่าง",
        "studio.selectAppAria": "เลือกแอปที่กำลังรันอยู่",
        "studio.noAppsOption": "ยังไม่มีแอปที่กำลังรัน",
        "studio.deepLinkOption": "พอร์ต {port} (กำลังเริ่มหรือกำหนดเอง)",
        "studio.refresh": "รีเฟรช",
        "studio.refreshing": "กำลังรีเฟรช...",
        "studio.refreshTitle": "รีเฟรชรายการแอปที่กำลังรันอยู่",
        "studio.pathAria": "พาธสำหรับดูตัวอย่าง",
        "studio.pathPlaceholder": "/พาธ?พารามิเตอร์",
        "studio.reload": "โหลดใหม่",
        "studio.reloadTitle": "โหลดหน้าตัวอย่างใหม่",
        "studio.viewportAria": "ขนาดหน้าจอตัวอย่าง",
        "studio.viewportDesktop": "เดสก์ท็อป",
        "studio.viewportMobile": "มือถือ",
        "studio.viewportDesktopTitle": "ดูตัวอย่างแบบเต็มจอเดสก์ท็อป",
        "studio.viewportMobileTitle": "ดูตัวอย่างกรอบมือถือ (390×844)",
        "studio.openPreview": "เปิดพรีวิว",
        "studio.openPreviewTitle": "เปิดหน้าตัวอย่างผ่านพร็อกซีในแท็บใหม่",
        "studio.openDirect": "เปิดตรง",
        "studio.openDirectTitle": "เปิดตรงผ่านพอร์ตบนเครื่อง (http://127.0.0.1:<port>) ในแท็บใหม่",
        "studio.openBrowser": "เบราว์เซอร์รีโมต",
        "studio.openBrowserTitle": "เปิดเบราว์เซอร์รีโมตที่ต้องยืนยันตัวตนในแท็บใหม่",
        "studio.emptyTitle": "ยังไม่มีแอปที่กำลังรันให้ดูตัวอย่าง",
        "studio.emptyBody": (
            "สั่งให้ claude ทางซ้ายช่วยเริ่มรัน dev server แล้วกดรีเฟรช "
            "เพื่อดูตัวอย่างแอปแบบสดที่นี่"
        ),
        "studio.emptyRefresh": "รีเฟรชรายการแอป",
        "studio.emptyDashboard": "กลับไปหน้าแดชบอร์ด",
        "studio.loadError": (
            "ไม่สามารถโหลดรายการแอปจาก /api/apps ได้ กดรีเฟรชเพื่อลองใหม่"
        ),
    },
    "zh": {
        "page.dashboardTitle": "HolyClauder — 仪表盘",
        "page.filesTitle": "HolyClauder — 文件",
        "page.studioTitle": "HolyClauder — 工作室",
        "nav.ariaLabel": "HolyClauder 导航",
        "nav.home": "主页",
        "nav.agent": "智能体",
        "nav.studio": "工作室",
        "nav.files": "文件",
        "nav.shell": "终端",
        "nav.database": "数据库",
        "nav.databaseTitle": "在新标签页中打开 pgAdmin",
        "nav.langSwitchToTh": "将界面和键盘切换为泰语",
        "nav.langSwitchToEn": "将界面和键盘切换为英语",
        "nav.settings": "设置",
        "nav.langLabel": "界面语言",
        "theme.ariaLabel": "界面主题",
        "theme.system": "跟随系统",
        "theme.light": "浅色",
        "theme.dark": "深色",
        "nav.keyboardShow": "显示屏幕键盘",
        "nav.keyboardHide": "隐藏屏幕键盘",
        "nav.upload": "上传",
        "nav.uploadTitle": "附加图片或文件",
        "upload.dropTitle": "拖放文件以上传",
        "upload.dropHintClaude": (
            "文件保存到 /workspace/.uploads/ 并以 @path 插入 Claude"
        ),
        "upload.dropHintShell": (
            "文件保存到 /workspace/.uploads/ 并粘贴到终端"
        ),
        "upload.uploading": "正在上传...",
        "upload.uploadedMedia": "已附加到 claude",
        "upload.uploadedFile": "已插入路径",
        "upload.uploadedShell": "已保存到 /workspace/.uploads/",
        "upload.copyPath": "复制路径",
        "upload.copied": "已复制！",
        "upload.reinsert": "重新插入",
        "upload.reinserted": "已插入！",
        "upload.dismiss": "关闭",
        "upload.errorGeneric": "上传失败",
        "upload.errorTooLarge": (
            "文件过大（每个文件最多 25 MiB，总计 50 MiB）"
        ),
        "upload.errorAuth": "需要身份验证 — 请刷新并重新登录",
        "upload.errorCsrf": "上传被安全检查拦截 — 请刷新页面后重试",
        "upload.errorNetwork": "上传时网络错误",
        "hero.title": "准备好开始 Vibe Coding 了吗？",
        "hero.subtitle": (
            "向 claude 描述你的应用，实时预览，并可一键撤销错误。"
        ),
        "hero.startCoding": "开始编程 (/claude)",
        "hero.openStudio": "打开分屏工作室 (/studio)",
        "hero.openFiles": "浏览文件",
        "hero.openShell": "打开终端",
        "hero.openDatabase": "数据库界面",
        "checklist.title": "首次运行状态检查",
        "checklist.summaryDefault": "开始使用",
        "checklist.summaryReady": "所有必需检查已就绪",
        "checklist.summaryNeedsSetup": "需要设置",
        "checklist.summaryChecking": "正在检查服务...",
        "checklist.summaryError": "状态检查不可用",
        "checklist.hide": "隐藏",
        "checklist.show": "显示",
        "checklist.recheck": "重新检查",
        "checklist.rechecking": "正在检查...",
        "checklist.copy": "复制",
        "checklist.copied": "已复制！",
        "checklist.requiredTag": "必需",
        "checklist.optionalTag": "可选",
        "checklist.loadError": "无法加载 /api/status。请点击“重新检查”重试。",
        "checklist.claudeTitle": "Claude Code (claude) — 登录后开始编程",
        "checklist.claudeHint": (
            "打开 /claude 使用 Claude Code 登录，或配置 Anthropic API token。"
        ),
        "checklist.claudeAction": "打开 /claude",
        "checklist.gitTitle": "Git 身份与终端 — 可选的个人提交作者",
        "checklist.gitHint": (
            "随时打开 /shell 运行命令，或设置你自己的 Git 姓名和邮箱。"
        ),
        "checklist.gitAction": "打开 /shell",
        "checklist.dbTitle": "PostgreSQL 与 pgAdmin — 内置数据库已就绪",
        "checklist.dbHint": (
            "在 pgAdmin 中查看表并运行 SQL 查询，无需暴露额外端口。"
        ),
        "checklist.dbAction": "打开 /database",
        "checklist.item.claude.name": "Claude Code (claude)",
        "checklist.item.claude.okOauth": "已配置 Claude Code OAuth 令牌。",
        "checklist.item.claude.okApiKey": "已配置 Anthropic API token。",
        "checklist.item.claude.missing": (
            "尚未配置。打开 /claude 使用 Claude Code 登录，或设置 "
            "ANTHROPIC_AUTH_TOKEN 或 ANTHROPIC_API_KEY。"
        ),
        "checklist.item.claude.placeholder": (
            "已配置的 Claude 凭据仍是占位值。请替换为真实的 Anthropic 令牌，"
            "或在 /claude 重新登录。"
        ),
        "checklist.item.claude.unreadable": (
            "无法读取 Claude 凭据设置。请在 /shell 中检查 ~/.claude/settings.json "
            "或 ~/.claude/.credentials.json，然后重新打开 /claude。"
        ),
        "checklist.item.postgres.name": "配套 PostgreSQL",
        "checklist.item.postgres.ok": (
            "正在接受连接，已为你的应用和 pgAdmin 准备就绪。"
        ),
        "checklist.item.postgres.unconfigured": (
            "未配置（未设置 PGHOST 和 DATABASE_URL）。如果你的应用需要数据库，"
            "请启动带 PostgreSQL 的 Core 栈。"
        ),
        "checklist.item.postgres.starting": (
            "PostgreSQL 仍在启动。请稍等几秒并点击“重新检查”。"
        ),
        "checklist.item.postgres.unreachable": (
            "无法连接 PostgreSQL。请确认配套 postgres 服务已在 Docker Compose 中运行。"
        ),
        "checklist.item.postgres.timeout": (
            "PostgreSQL 健康检查超时。请检查容器健康状态或点击“重新检查”。"
        ),
        "checklist.item.postgres.misconfigured": (
            "PostgreSQL 连接设置（PGHOST、PGPORT 或 DATABASE_URL）看起来无效。"
        ),
        "checklist.item.gh.name": "GitHub CLI (gh)",
        "checklist.item.gh.okEnv": "已通过环境令牌完成身份验证。",
        "checklist.item.gh.okHosts": "已通过 hosts.yml 离线完成身份验证。",
        "checklist.item.gh.keyring": (
            "在 hosts.yml 中找到账号，但其令牌位于主机桌面钥匙串中，"
            "无法在此容器内读取。请在 /shell 中运行 gh auth login。"
        ),
        "checklist.item.gh.missing": (
            "可选：在 /shell 中登录，以推送仓库或创建拉取请求。"
        ),
        "checklist.item.gh.corrupted": (
            "gh hosts.yml 不可读或 YAML 无效。请在 /shell 中运行 gh auth login 重新创建。"
        ),
        "checklist.item.git.name": "Git 身份",
        "checklist.item.git.ok": "已配置持久化的提交作者身份。",
        "checklist.item.git.ephemeral": (
            "身份当前可用，但存储在 ~/.config/git/config 之外，容器重建后会重置。"
            "请在 /shell 中将其保存到持久化配置。"
        ),
        "checklist.item.git.placeholder": (
            "正在使用默认占位身份（HolyClauder User）。请在持久化 Git 配置中"
            "设置真实姓名和邮箱，以便提交在容器重建后仍然保留。"
        ),
        "checklist.item.git.missing": (
            "尚未设置 Git user.name 或 user.email。请在提交前在持久化 Git 配置中"
            "设置两者。"
        ),
        "checklist.item.git.error": (
            "无法读取 Git 配置。请在 /shell 中检查你的配置。"
        ),
        "checklist.item.docker.name": "Docker 套接字",
        "checklist.item.docker.ok": "Docker 守护进程套接字可访问。",
        "checklist.item.docker.unmounted": (
            "未挂载 Docker 套接字（可选）。容器内开发服务器和预览仍可正常工作。"
        ),
        "checklist.item.docker.permDenied": (
            "已挂载 Docker 套接字，但权限被拒绝。请检查套接字组访问权限或容器启动日志。"
        ),
        "checklist.item.docker.external": (
            "已配置外部 DOCKER_HOST（未在本地探测）。"
        ),
        "checklist.item.docker.unreachable": (
            "Docker 套接字存在，但守护进程未响应 /_ping。"
        ),
        "checklist.item.genericError": (
            "此检查返回了意外错误。请点击“重新检查”重试。"
        ),
        "apps.title": "运行中的应用",
        "apps.badgeReady": "预览就绪",
        "apps.countOne": "1 个运行中",
        "apps.countMany": "{n} 个运行中",
        "apps.refresh": "刷新",
        "apps.refreshing": "正在刷新...",
        "apps.emptyTitle": "尚未检测到运行中的 Web 应用",
        "apps.emptyBody": (
            "让 claude 启动开发服务器或 Docker 应用。活跃的 Web 端口会出现在这里，"
            "并提供一键预览和工作室链接。"
        ),
        "apps.startClaude": "开始编程 (/claude)",
        "apps.emptyAction": "打开工作室",
        "apps.studio": "工作室",
        "apps.preview": "预览",
        "apps.open": "打开",
        "apps.openDirectTitle": "在新标签页中直接通过本地主机打开",
        "apps.sourceContainer": "容器内",
        "apps.sourceDocker": "Docker 同级容器",
        "apps.loadError": "无法从 /api/apps 加载运行中的应用。",
        "apps.retry": "重试",
        "apps.browser": "远程浏览器",
        "apps.browserTitle": "在远程浏览器中打开此应用",
        "browser.open": "打开远程浏览器",
        "browser.openTitle": "在新标签页中打开需认证的远程浏览器",
        "browser.disabled": "远程浏览器已禁用",
        "browser.disabledTitle": (
            "远程浏览器已禁用。设置 HOLYCLAUDER_BROWSER_ENABLED=1 并重启容器栈。"
        ),
        "browser.pickerTitle": "远程浏览器 — 打开应用",
        "browser.pickerSubtitle": "选择一个运行中的应用，或在地址栏输入任意 URL。",
        "browser.pickerAddressLabel": "地址",
        "browser.pickerAddressPlaceholder": "https://example.com",
        "browser.pickerAddressInvalid": (
            "请输入 http:// 或 https:// URL，或 host:port（例如 "
            "localhost:5173）。"
        ),
        "browser.pickerGo": "前往",
        "browser.pickerRefresh": "刷新",
        "browser.pickerEmpty": "尚未检测到运行中的应用。",
        "browser.pickerEmptyHint": "在终端启动开发服务器或运行同级容器，然后刷新。",
        "browser.pickerError": "无法加载运行中的应用。",
        "browser.pickerOpen": "打开",
        "browser.pickerSourceContainer": "容器内 · localhost",
        "browser.pickerSourceHost": "主机网关",
        "browser.pickerSourceSibling": "同级容器",
        "browser.pickerLangLabel": "语言",
        "projects.title": "工作区项目与时间机器",
        "projects.badgeReady": "/workspace",
        "projects.emptyTitle": "你的项目和检查点会显示在这里",
        "projects.emptyBody": (
            "使用 claude 或终端在 /workspace 中创建项目，或通过文件浏览器"
            "上传文件开始构建。"
        ),
        "projects.browseFiles": "打开文件",
        "projects.openFiles": "文件",
        "projects.save": "保存",
        "projects.saveCheckpoint": "保存检查点",
        "projects.saving": "正在保存...",
        "projects.undo": "撤销",
        "projects.undoing": "正在撤销...",
        "projects.redo": "重做",
        "projects.redoing": "正在重做...",
        "projects.notePlaceholder": "可选备注（例如：Working login）",
        "projects.timelineShow": "时间线",
        "projects.timelineHide": "隐藏时间线",
        "projects.timelineLoading": "正在加载检查点...",
        "projects.timelineEmpty": "尚无已保存的检查点。",
        "projects.timelineError": "无法加载检查点时间线。",
        "projects.restorePoint": "恢复到此时间点",
        "projects.restoring": "正在恢复...",
        "projects.currentPoint": "当前",
        "projects.statusUntracked": "尚未跟踪",
        "projects.statusAllSaved": "全部已保存",
        "projects.statusUnsaved": "未保存的更改",
        "projects.checkpointOne": "1 个检查点",
        "projects.checkpointMany": "{n} 个检查点",
        "projects.latestLabel": "最新：",
        "projects.env": ".env",
        "projects.envTitle": "在掩码编辑器中打开 .env",
        "projects.envExampleTitle": "从 .env.example 创建 .env",
        "projects.zip": "ZIP",
        "projects.downloadZip": "下载 ZIP",
        "projects.downloadZipTitle": (
            "下载干净的项目 ZIP（默认排除 node_modules、.git、缓存、"
            ".uploads、.env 和私钥文件）"
        ),
        "projects.includeEnv": "包含 .env 和密钥",
        "projects.includeEnvTitle": (
            "选择将 .env 和私钥（*.pem、*.key）文件包含在 ZIP 归档中"
        ),
        "projects.refresh": "刷新",
        "projects.loadError": "无法从 /workspace 加载项目。",
        "projects.retry": "重试",
        "projects.feedbackSaved": "检查点已保存。",
        "projects.feedbackNoChanges": "已是最新 — 没有新的更改需要保存。",
        "projects.feedbackUndone": (
            "已恢复之前的状态。如果想找回，请点击“重做”。"
        ),
        "projects.feedbackAlreadyTarget": "已处于该检查点。",
        "projects.feedbackRedone": "已恢复撤销前的工作。",
        "projects.feedbackError": "操作失败。请重试。",
        "projects.feedbackSecretsProtected": "密钥文件已自动受到 Git 保护。",
        "files.title": "工作区文件",
        "files.subtitle": (
            "浏览 /workspace，上传文件，并安全地编辑配置或 .env 密钥。"
        ),
        "files.uploadsShortcut": ".uploads",
        "files.uploadsShortcutTitle": "打开 /workspace/.uploads",
        "files.downloadsShortcut": ".downloads",
        "files.downloadsShortcutTitle": "打开 /workspace/.downloads（远程浏览器下载）",
        "files.upload": "上传",
        "files.uploadTitle": (
            "上传文件到此文件夹（每个文件最多 25 MiB，每次请求 50 MiB）"
        ),
        "files.newFolder": "新建文件夹",
        "files.newFile": "新建文件",
        "files.showHidden": "显示隐藏文件",
        "files.refresh": "刷新",
        "files.downloadZip": "下载 ZIP",
        "files.downloadZipTitle": (
            "将此文件夹下载为干净的 ZIP（默认排除 node_modules、.git、缓存、"
            ".uploads、.env 和私钥文件）"
        ),
        "files.includeEnv": "包含 .env 和密钥",
        "files.includeEnvTitle": (
            "选择将 .env 和私钥（*.pem、*.key）文件包含在 ZIP 归档中"
        ),
        "files.actionZip": "ZIP",
        "files.actionZipTitle": "将文件夹下载为 ZIP",
        "files.upDir": "上一级文件夹",
        "files.editEnv": "编辑 .env",
        "files.createEnvFromExample": "从 .env.example 创建 .env",
        "files.envQuickHint": "在掩码视图中安全管理 API 密钥",
        "files.envExampleHint": (
            "发现 .env.example — 一键创建私有 .env (0600)"
        ),
        "files.emptyDir": "此文件夹为空。",
        "files.loading": "正在加载...",
        "files.dropHint": "将文件拖放到此处以上传到该文件夹",
        "files.colName": "名称",
        "files.colSize": "大小",
        "files.colActions": "操作",
        "files.actionOpen": "打开",
        "files.actionDownload": "下载",
        "files.actionRename": "重命名",
        "files.actionDelete": "删除",
        "files.editorEmptyTitle": "未选择文件",
        "files.editorEmptyBody": (
            "在左侧选择一个文件以查看或编辑纯文本（最大 1 MiB），"
            "或打开 .env 文件以使用掩码值配置 API 密钥。"
        ),
        "files.save": "保存",
        "files.saving": "正在保存...",
        "files.saved": "已保存",
        "files.revert": "还原",
        "files.close": "关闭",
        "files.unsaved": "未保存的更改",
        "files.lines": "行",
        "files.modeMasked": "掩码键值",
        "files.modeRaw": "原始文本",
        "files.revealAll": "全部显示",
        "files.hideAll": "全部隐藏",
        "files.reveal": "显示",
        "files.hide": "隐藏",
        "files.addVar": "添加变量",
        "files.removeVar": "移除",
        "files.keyPlaceholder": "KEY_NAME",
        "files.valuePlaceholder": "密钥值",
        "files.maskedNotice": (
            "为便于安全共享屏幕，值默认被掩码。"
        ),
        "files.envEmptyKv": (
            "尚无键值条目。请点击“添加变量”或切换到“原始文本”。"
        ),
        "files.gitignoreWarningTitle": (
            "安全警告：此 .env 文件未被 Git 忽略！"
        ),
        "files.gitignoreWarningBody": (
            "如果现在提交，你的 API 密钥或机密可能会被推送到 GitHub。"
        ),
        "files.gitignoreTrackedNote": (
            "注意：此文件已被 Git 跟踪。添加到 .gitignore 只会阻止将来未跟踪的文件；"
            "请在 /shell 中运行 git rm --cached 取消跟踪。"
        ),
        "files.gitignoreFixBtn": "将 .env 添加到 .gitignore",
        "files.gitignoreFixing": "正在添加...",
        "files.gitignoreFixed": (
            "已添加到 .gitignore — Git 现在会忽略此文件。"
        ),
        "files.fallbackBinaryTitle": "二进制或非 UTF-8 文件",
        "files.fallbackBinaryBody": (
            "此文件包含二进制数据，无法作为纯文本编辑。"
        ),
        "files.fallbackLargeTitle": "文件超过 1 MiB 编辑器限制",
        "files.fallbackLargeBody": (
            "大于 1 MiB 的文件无法在浏览器编辑器中打开。请改为下载该文件。"
        ),
        "files.fallbackDownload": "下载文件",
        "files.modalCancel": "取消",
        "files.modalConfirm": "确认",
        "files.modalDeleteTitle": "确认删除",
        "files.modalDeleteBodyFile": (
            "永久删除此文件？此操作无法撤销。"
        ),
        "files.modalDeleteBodyDir": (
            "永久删除此文件夹及其中的所有内容？此操作无法撤销。"
        ),
        "files.modalDeleteBtn": "永久删除",
        "files.modalNewFolderTitle": "创建新文件夹",
        "files.modalNewFolderPlaceholder": "文件夹名称",
        "files.modalNewFolderBtn": "创建文件夹",
        "files.modalNewFileTitle": "创建新文件",
        "files.modalNewFilePlaceholder": "文件名（例如 .env 或 notes.md）",
        "files.modalNewFileBtn": "创建文件",
        "files.modalRenameTitle": "重命名项目",
        "files.modalRenamePlaceholder": "新名称",
        "files.modalRenameBtn": "重命名",
        "files.modalUnsavedTitle": "未保存的更改",
        "files.modalUnsavedBody": (
            "你有未保存的更改。要丢弃它们并继续吗？"
        ),
        "files.modalDiscardBtn": "丢弃更改",
        "files.statusUploaded": "已上传",
        "files.statusCreatedFolder": "已创建文件夹",
        "files.statusCreatedEnv": (
            "已从 .env.example 创建 .env (0600)"
        ),
        "files.statusRenamed": "已重命名",
        "files.statusDeleted": "已删除",
        "files.errorGeneric": "操作失败",
        "files.errorNetwork": "网络错误 — 请重试",
        "studio.agentPaneAria": "智能体终端",
        "studio.previewPaneAria": "应用实时预览",
        "studio.agentFrameTitle": "Claude Code 智能体 (claude)",
        "studio.previewFrameTitle": "应用实时预览",
        "studio.splitterAria": "调整智能体和预览窗格大小",
        "studio.mobileTabsAria": "在智能体和预览之间切换",
        "studio.tabAgent": "智能体",
        "studio.tabPreview": "预览",
        "studio.selectAppAria": "选择运行中的应用",
        "studio.noAppsOption": "没有运行中的应用",
        "studio.deepLinkOption": "端口 {port}（正在启动或自定义）",
        "studio.refresh": "刷新",
        "studio.refreshing": "正在刷新...",
        "studio.refreshTitle": "刷新运行中的应用列表",
        "studio.pathAria": "预览路径",
        "studio.pathPlaceholder": "/path?query",
        "studio.reload": "重新加载",
        "studio.reloadTitle": "重新加载预览",
        "studio.viewportAria": "预览视口大小",
        "studio.viewportDesktop": "桌面",
        "studio.viewportMobile": "手机",
        "studio.viewportDesktopTitle": "全宽桌面预览",
        "studio.viewportMobileTitle": "手机预览框 (390×844)",
        "studio.openPreview": "打开预览",
        "studio.openPreviewTitle": "在新标签页中打开代理预览",
        "studio.openDirect": "直接打开",
        "studio.openDirectTitle": (
            "在新标签页中通过本地主机 (http://127.0.0.1:<port>) 直接打开"
        ),
        "studio.openBrowser": "远程浏览器",
        "studio.openBrowserTitle": "在新标签页中打开需认证的远程浏览器",
        "studio.emptyTitle": "尚无可预览的运行中应用",
        "studio.emptyBody": (
            "让左侧的 claude 启动你的开发服务器，然后点击“刷新”在此实时查看你的应用。"
        ),
        "studio.emptyRefresh": "刷新应用",
        "studio.emptyDashboard": "返回仪表盘",
        "studio.loadError": (
            "无法从 /api/apps 加载运行中的应用。请点击“刷新”重试。"
        ),
    },
}


def translate(key: str, lang: str = DEFAULT_LANG) -> str:
    """Return the localized string for *key*, falling back to English."""
    catalog = UI_STRINGS.get(lang, UI_STRINGS[DEFAULT_LANG])
    if key in catalog:
        return catalog[key]
    return UI_STRINGS[DEFAULT_LANG].get(key, key)


def ui_strings_json() -> str:
    """Serialize ``UI_STRINGS`` safely for inline ``<script>`` embedding."""
    raw = json.dumps(UI_STRINGS, ensure_ascii=False, separators=(",", ":"))
    # Escape closing script tags / HTML comment starts so inline JS stays safe.
    return raw.replace("</", "<\\/").replace("<!--", "<\\!--")
