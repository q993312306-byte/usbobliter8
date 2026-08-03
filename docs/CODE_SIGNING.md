# Windows 代码签名（免费公开发布）

UsbObliter8 面向免费公开使用。要减少 Windows SmartScreen「未知发布者」拦截，发布产物需要对 `UsbObliter8.exe`（以及安装包）做 Authenticode 签名。

仓库已经接好两条路径：

1. **推荐（免费）**：SignPath Foundation 开源签名
2. **可选**：你自己的 PFX / 代码签名证书（本地或 CI secrets）

## 1. SignPath Foundation（推荐，免费）

SignPath 为符合条件的开源项目提供免费代码签名，私钥保存在他们的 HSM 中，不需要你购买 EV 证书。

### 你需要做的一次性申请

1. 打开 <https://signpath.io/product/open-source>（或 <https://signpath.org/>）
2. 申请 Open Source / Community 免费额度
3. 填写信息时可参考：

| 字段 | 建议内容 |
|---|---|
| Repository | `https://github.com/q993312306-byte/usbobliter8` |
| Project | UsbObliter8 Windows 11 Edition |
| Why signing | Free public erase tool; unsigned EXEs are blocked by SmartScreen |
| License | MIT |

审批通常需要若干工作日。

### 批准后在 SignPath 控制台配置

1. 创建 Project，slug 建议：`usbobliter8`
2. 链接本 GitHub 仓库，并安装 **SignPath GitHub App**
3. 创建 Signing Policy，slug 建议：`release-signing`
4. 创建 Artifact Configuration，slug 建议：`usbobliter8-exe`
   - 类型：Windows Authenticode / single PE file（不是 zip）
   - 目标文件名：`UsbObliter8.exe`
   - CI 使用 `actions/upload-artifact@v7` 且 `archive: false` 直接上传该 EXE
5. 生成 API Token（Submitter 权限）
6. Trusted Build System 选择 GitHub.com，并允许本仓库的
   `.github/workflows/build.yml`

### 在 GitHub 仓库添加 Secrets

Settings → Secrets and variables → Actions：

| Secret | 含义 |
|---|---|
| `SIGNPATH_API_TOKEN` | SignPath API token |
| `SIGNPATH_ORG_ID` | Organization ID（UUID） |

可选 Variables（有默认值）：

| Variable | 默认 | 含义 |
|---|---|---|
| `SIGNPATH_PROJECT_SLUG` | `usbobliter8` | Project slug |
| `SIGNPATH_SIGNING_POLICY_SLUG` | `release-signing` | Policy slug |
| `SIGNPATH_ARTIFACT_CONFIGURATION_SLUG` | `usbobliter8-exe` | Artifact config slug |

配置完成后，推送到 `main` / `v*` tag / PR 时，CI 会在检测到 `SIGNPATH_API_TOKEN` 后自动提交签名请求，并用签名后的 EXE 重新打包。

## 2. 自有 PFX 证书（可选）

适合你已经有代码签名证书，或只想本地验证流水线。

```powershell
$env:USBOBLITER8_SIGN_PFX = 'C:\path\to\codesign.pfx'
$env:USBOBLITER8_SIGN_PASSWORD = '********'
# 可选：$env:USBOBLITER8_SIGN_TIMESTAMP_URL = 'http://timestamp.digicert.com'
.\scripts\build_windows.ps1
```

CI 也可设置同名 secrets：`USBOBLITER8_SIGN_PFX`（Base64）、`USBOBLITER8_SIGN_PASSWORD`。

## 3. 仅开发自测：自签名证书

**不能**消除 SmartScreen，只用于验证 `signtool` 流程：

```powershell
.\scripts\new_dev_codesign_cert.ps1
$env:USBOBLITER8_SIGN_PFX = '.\certs\usbobliter8-dev.pfx'
$env:USBOBLITER8_SIGN_PASSWORD = 'UsbObliter8-Dev-Only'
.\scripts\build_windows.ps1 -AllowSelfSigned
```

`certs/*.pfx` 已被 `.gitignore` 忽略，切勿提交或随公开发布包分发。

## 4. 如何确认已签名

在 Windows 上：

```powershell
Get-AuthenticodeSignature .\dist\UsbObliter8\UsbObliter8.exe
```

或右键 EXE → 属性 → 数字签名。公开发布应看到由受信任 CA / SignPath 签发的有效签名。

## 当前状态

- 构建与 CI 已预留 SignPath / PFX 钩子
- **在 SignPath 批准并写入 Secrets 之前，公开构建仍可能是未签名的**
- 这不阻止源码与便携包分发；只是 Windows 可能继续提示未知发布者
