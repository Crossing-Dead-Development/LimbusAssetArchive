# Third-party components / 第三方元件

The source repository contains no third-party binaries. The MSI installers
published on the Releases page bundle the following components, each under its
own license:

| Component | Path in app | License |
|---|---|---|
| Python 3.14 embeddable package | `app/python/` | [PSF License](https://docs.python.org/3/license.html) |
| .NET 10 Runtime | `app/runtime/` | [MIT](https://github.com/dotnet/runtime/blob/main/LICENSE.TXT) |
| AssetStudioModCLI (AssetStudio fork) | `app/tools/AssetStudio/` | [MIT](https://github.com/Perfare/AssetStudio/blob/master/LICENSE) and bundled dependency licenses |
| vgmstream | `app/tools/vgmstream/` | ISC-style, see `COPYING` in that folder |
| FMOD (`fmod.dll`, used by AssetStudio) | `app/tools/AssetStudio/` | Proprietary – © Firelight Technologies Pty Ltd, [FMOD EULA](https://www.fmod.com/licensing) |
