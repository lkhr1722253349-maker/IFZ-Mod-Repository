# IFZ Mod Repository

《无感染区》社区模组目录。IFZ Mod Hub 从 `catalog.json` 拉取目录。

## 自动投稿

1. 在自己的公开 GitHub 仓库发布 Release，附上源码和许可证。把单个 BepInEx 插件 DLL 放在 ZIP 根目录，上传到 Release。
2. 填写 [MOD 投稿表单](https://github.com/lkhr1722253349-maker/IFZ-Mod-Repository/issues/new?template=submit-mod.yml)。Release 的所有者必须与投稿账号相同。更新沿用原模组 ID，并填写更高版本号。
3. GitHub Actions 自动检查 ZIP、目录位置、版本和依赖，并计算 ZIP 与 DLL 的 SHA-256。通过后自动上架，并在 Issue 留下结果。失败时可编辑 Issue 重试。
4. 玩家在 **MOD → 社区仓库** 刷新后即可看到发布。安装由玩家点击触发。

组装规则：一个 ZIP 一个托管 DLL，ZIP 和解压后的 DLL 均最多 24 MiB。自动检查只验证发布格式、来源与下载完整性；模组代码未经人工审查。

## 目录字段

- `id` 是全局唯一 ID。自动生成的 ID 为 `作者--模组ID`。
- `folder` 和 `file` 指定 `BepInEx/plugins/<folder>/<file>`，升级保持路径稳定。
- `version`、`gameVersion`、`loader`、`dependencies` 和 `license` 记录发布信息。
- `sourceUrl` 指向作者源码，`downloadUrl` 固定到 Release 版本。
- `sha256` 和 `dllSha256` 用于校验下载。
