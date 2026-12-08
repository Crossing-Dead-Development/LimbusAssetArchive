# Limbus Asset Archive

跨越死亡 / Crossing Dead

本機執行的 Windows 工具：從你自己電腦上的 Limbus Company 遊戲目錄與快取中解出圖片、影片與音訊，
整理成去重複、可搜尋、可預覽的素材庫。

A local-only Windows tool that extracts images, video and audio from your own
Limbus Company installation and cache into a de-duplicated, searchable asset
library with a built-in preview.

> 非官方同人專案，與 Project Moon 無關。詳見 [NOTICE.md](NOTICE.md)。
> Unofficial fan project, not affiliated with Project Moon. See [NOTICE.md](NOTICE.md).

## 功能 / Features

- 透過 AssetStudioModCLI 解開 Unity bundle（遊戲資料夾及 `LocalLow` 快取）：Texture2D / Sprite → PNG、VideoClip / MovieTexture、AudioClip → WAV  
  Unpacks Unity bundles (game folder and `LocalLow` cache) via AssetStudioModCLI:
  Texture2D / Sprite → PNG, VideoClip / MovieTexture, AudioClip → WAV
- 透過 vgmstream 解碼 FMOD `.bank` / `.fsb` 音效庫  
  Decodes FMOD `.bank` / `.fsb` sound banks via vgmstream
- 以 SHA-256 去重複，存入 SQLite 素材庫（`archive.sqlite3`），所有原始名稱與來源都保留為別名  
  SHA-256 de-duplication into a SQLite library (`archive.sqlite3`) that keeps
  every original name and source as an alias
- 增量解包：依指紋略過未變更的批次  
  Incremental runs: unchanged batches are skipped by fingerprint
- 依原始 Unity 容器路徑（無則依檔名）分類至 `media/Images`、`media/Video`、`media/Audio`、`media/Unclassified`；
  規則可自行編輯（`classification-rules.json`），並可對既有素材庫就地重新分類  
  Classification by original Unity container path (filename fallback) into
  `media/Images`, `media/Video`, `media/Audio`, `media/Unclassified`;
  user-editable rules (`classification-rules.json`) and in-place reclassification
  of an existing library
- 收藏資源：以 SHA-256 保存在各素材庫中，支援搜尋、篩選、分頁、預覽與另存  
  Favorites stored per library by SHA-256, with search, filters, paging, preview and export
- 測試模式（樣本批次）、停止／續跑、每次執行的日誌及 XML 素材清單  
  Test mode (sample batch), stop/resume, per-run logs and XML asset lists
- 三語介面（繁體中文／简体中文／English）、原生 Win32 介面、分頁預覽與「另存素材」  
  Trilingual UI (繁體中文 / 简体中文 / English), native Win32 interface, preview with
  paging and "save asset as"
- 全程離線，不上傳任何資料  
  Everything runs offline; nothing is uploaded

## 安裝 / Install

從 [Releases](../../releases) 下載 `LimbusAssetArchive-<版本>-Setup-x64.exe`，啟動時選擇安裝語言（繁體中文／简体中文／English），
安裝後主程式也可隨時切換語言。安裝包未簽章，需系統管理員權限。請將素材庫放在安裝資料夾之外。

Download `LimbusAssetArchive-<version>-Setup-x64.exe` from [Releases](../../releases).
Setup asks for the installer language (繁體中文 / 简体中文 / English); the app itself
can switch languages at any time. The installer is unsigned and needs administrator rights.
Keep your asset library outside the installation folder.

## 專案結構 / Repository layout

| 路徑 / Path | 用途 / Purpose |
|---|---|
| `app/archive_core.py` | 解包流程、SQLite 素材庫、查詢 / Extraction pipeline, SQLite library, queries |
| `app/native.py` | 原生 Win32 介面（ctypes）/ Native Win32 UI (ctypes) |
| `app/classification.py` | 容器路徑／檔名分類器及 XML 中繼資料索引 / Container-path / filename classifier and XML metadata index |
| `app/classification-default.json` | 內建預設分類規則 / Built-in default classification rules |
| `app/Debug-Start.cmd` | 附主控台啟動以便診斷 / Start with a console for diagnostics |
| `launcher/` | `LimbusAssetArchive.exe` 的 Go 原始碼（啟動 `pythonw native.py`）/ Go source for `LimbusAssetArchive.exe` (starts `pythonw native.py`) |
| `Installer.wxs`, `installer/` | WiX 5 安裝專案、語系檔、安裝啟動器（`setup.go`）及打包工具 / WiX 5 installer project, localisation, Setup launcher (`setup.go`) and packaging helpers |
| `Build-MSI.ps1` / `Build-MSI.cmd` | 安裝程式建置腳本 / Setup build script |

## 從原始碼建置 / Building from source

本儲存庫只包含原始碼，程式內附的執行環境與工具**不在**版本控制中（見 [THIRD_PARTY_NOTICES.md](THIRD_PARTY_NOTICES.md)）。
`Installer.wxs` 列出了所有安裝檔案，因此建置時必須具備以下資料夾：

The repository holds only source code. The runtimes and tools that the app
bundles are **not** committed (see [THIRD_PARTY_NOTICES.md](THIRD_PARTY_NOTICES.md)).
`Installer.wxs` lists every payload file, so the build needs exactly these folders:

```
app/python/                 Python 3.14 embeddable package (x64)
app/runtime/                .NET 10 runtime (dotnet.exe, host/, shared/)
app/tools/AssetStudio/      AssetStudioModCLI (net10.0) + dependencies
app/tools/vgmstream/        vgmstream-cli + DLLs
app/LimbusAssetArchive.exe  built from launcher/
```

取得相同檔案最簡單的方式，是對已發布的安裝程式做管理員解壓。Setup EXE 是在啟動器後面附加 ZIP，
內含 `payload.cab` 和各語言 MSI；用任一 ZIP 工具將所有項目解到同一資料夾，再執行：

The simplest way to get identical payloads is an administrative extract of a
released installer. The Setup EXE is a launcher with an appended ZIP holding
`payload.cab` and the per-language MSIs; open it with any ZIP tool, extract all
entries into one folder, then:

```powershell
msiexec /a LimbusAssetArchive-1.0.3-en-US-x64.msi TARGETDIR=C:\lae-extract /qn
```

然後將解出的程式檔案複製到 `app/`。  
Then copy the extracted program files into `app/`.

建置主程式啟動器（Go 1.21+；`icon.syso` 內嵌圖示）：  
Build the launcher (Go 1.21+; `icon.syso` embeds the icon):

```powershell
cd launcher
go build -ldflags=-H=windowsgui -o ..\app\LimbusAssetArchive.exe .
```

建置安裝啟動器：  
Build the Setup launcher:

```powershell
cd installer
go build -ldflags=-H=windowsgui -o SetupLauncher.exe setup.go
```

建置安裝程式（需要 .NET 10 SDK 及 `app/python/`；首次執行時會自動下載 WiX 5.0.2）。
會產生三份共用同一個 CAB 的語言 MSI，並打包成單一 `dist/LimbusAssetArchive-<版本>-Setup-x64.exe`：

Build the installer (needs the .NET 10 SDK and `app/python/`; WiX 5.0.2 is
fetched on first run). It builds three localized MSI databases sharing one CAB
and packs them into a single `dist/LimbusAssetArchive-<version>-Setup-x64.exe`:

```powershell
.\Build-MSI.cmd
```

輸出位於 `dist/`；失敗時請查看 `Build-MSI.log`。  
Output goes to `dist/`. On failure, check `Build-MSI.log`.

開發時，備妥 `app/python/` 後可直接用 `app\Debug-Start.cmd` 啟動程式。  
For development you can run the app directly with `app\Debug-Start.cmd`
once `app/python/` is in place.

## 授權 / License

原始碼採用 [MIT](LICENSE) 授權。Limbus Company 標誌及其衍生圖像版權屬於 Project Moon，不在 MIT 授權範圍內；
詳見 [NOTICE.md](NOTICE.md)。內附的第三方元件各自沿用其原有授權。

Source code: [MIT](LICENSE). The Limbus Company emblem and derived images are
© Project Moon and are not covered by the MIT License; see [NOTICE.md](NOTICE.md).
Bundled third-party components keep their own licenses.
