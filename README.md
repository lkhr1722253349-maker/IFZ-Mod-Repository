# IFZ Mod Repository

《无感染区》社区模组目录，供 IFZ Mod Hub 浏览和安装。目录只收录经过维护者审核的版本。

## 投稿

1. 在自己的公开 GitHub 仓库发布一个 Release，附上源码、许可证和游戏版本说明。
2. 上传 ZIP。第一版每个 ZIP 只包含一个位于根目录的 BepInEx 插件 DLL。依赖作为独立模组列出。
3. 到本仓库的 [投稿表单](https://github.com/lkhr1722253349-maker/IFZ-Mod-Repository/issues/new?template=submit-mod.yml) 填写信息。懂 Git 的作者也可提交修改 `catalog.json` 的 PR。
4. 维护者核对来源、DLL、许可与兼容性，计算 ZIP 和 DLL 的 SHA-256，再登记该版本。发布新版需再次投稿。

## 目录字段

- `id` 为全局唯一的模组标识。
- `folder` 和 `file` 指定 `BepInEx/plugins/<folder>/<file>`，同一模组升级时保持稳定。
- `version` 使用数字版本，例如 `1.2.0`。
- `gameVersion`、`loader`、`dependencies` 和 `license` 记录适用范围。
- `sourceUrl` 指向公开源码，`downloadUrl` 指向对应版本的 GitHub Release ZIP。
- `sha256` 校验 ZIP，`dllSha256` 校验 DLL。提交新版本时一并更新。

上传的 DLL 会由游戏内的模组加载器执行。请只提交你有权发布的代码和资源。依赖请先按目录条目手动安装。
