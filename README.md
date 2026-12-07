# Limbus Asset Archive

跨越死亡 / Crossing Dead

A local-only Windows tool that extracts images, video and audio from your own
Limbus Company installation and cache into a de-duplicated, searchable asset
library with a built-in preview.

本機執行的 Windows 工具：從你自己電腦上的 Limbus Company 遊戲目錄與快取中解出圖片、影片與音訊，
整理成去重複、可搜尋、可預覽的素材庫。

> Unofficial fan project, not affiliated with Project Moon. See [NOTICE.md](NOTICE.md).
> 非官方同人專案，與 Project Moon 無關。

## Features / 功能

- Unpacks Unity bundles (game folder and `LocalLow` cache) via AssetStudioModCLI:
  Texture2D / Sprite → PNG, VideoClip / MovieTexture, AudioClip → WAV
- Decodes FMOD `.bank` / `.fsb` sound banks via vgmstream
- SHA-256 de-duplication into a SQLite library (`archive.sqlite3`) that keeps
  every original name and source as an alias
- Incremental runs: unchanged batches are skipped by fingerprint
- Classification by original Unity container path (filename fallback) into
  `media/Images`, `media/Video`, `media/Audio`, `media/Unclassified`;
  user-editable rules (`classification-rules.json`) and in-place reclassification
  of an existing library
- Test mode (sample batch), stop/resume, per-run logs and XML asset lists
- Bilingual UI (繁體中文 / English), native Win32 interface, preview with paging
  and "save asset as"
- Everything runs offline; nothing is uploaded

## Install / 安裝

Download an MSI from [Releases](../../releases). The two languages
(`zh-TW` / `en-US`) are alternatives; the app itself can switch languages.
The installer is unsigned and needs administrator rights.

從 [Releases](../../releases) 下載 MSI（繁中或英文任選一個）。安裝包未簽章，需系統管理員權限。
請將素材庫放在安裝資料夾之外。

## Repository layout / 專案結構

| Path | Purpose |
|---|---|
| `app/archive_core.py` | Extraction pipeline, SQLite library, queries |
| `app/native.py` | Native Win32 UI (ctypes) |
| `app/classification.py` | Container-path / filename classifier and XML metadata index |
| `app/classification-default.json` | Built-in default classification rules |
| `app/Debug-Start.cmd` | Start with a console for diagnostics |
| `launcher/` | Go source for `LimbusAssetArchive.exe` (starts `pythonw native.py`) |
| `Installer.wxs`, `installer/` | WiX 5 installer project and localisation |
| `Build-MSI.ps1` / `Build-MSI.cmd` | MSI build script |

## Building from source / 從原始碼建置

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

The simplest way to get identical payloads is an administrative extract of a
released MSI:

```powershell
msiexec /a LimbusAssetArchive-0.3.6-en-US-x64.msi TARGETDIR=C:\lae-extract /qn
```

Then copy the extracted program files into `app/`.

Build the launcher (Go 1.21+; `icon.syso` embeds the icon):

```powershell
cd launcher
go build -ldflags=-H=windowsgui -o ..\app\LimbusAssetArchive.exe .
```

Build the MSIs (needs the .NET 10 SDK; WiX 5.0.2 is fetched on first run):

```powershell
.\Build-MSI.cmd
# or one language only
powershell -ExecutionPolicy Bypass -File .\Build-MSI.ps1 -Language zh-TW
```

Output goes to `dist/`. On failure, check `Build-MSI.log`.

For development you can run the app directly with `app\Debug-Start.cmd`
once `app/python/` is in place.

## License / 授權

Source code: [MIT](LICENSE). The Limbus Company emblem and derived images are
© Project Moon and are not covered by the MIT License; see [NOTICE.md](NOTICE.md).
Bundled third-party components keep their own licenses.
