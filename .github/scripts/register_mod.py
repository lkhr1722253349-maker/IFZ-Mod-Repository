import base64
import hashlib
import io
import json
import os
import re
import stat
import struct
import time
from pathlib import Path
from urllib.error import HTTPError, URLError
from urllib.parse import quote, unquote, urlsplit
from urllib.request import HTTPRedirectHandler, Request, build_opener
from zipfile import BadZipFile, ZipFile

MAX_PACKAGE = 24 * 1024 * 1024
MAX_CATALOG = 512 * 1024
API_HOST = "api.github.com"
ASSET_HOSTS = {"github.com", "release-assets.githubusercontent.com", "objects.githubusercontent.com"}
SLUG = re.compile(r"[a-z0-9][a-z0-9-]{0,31}\Z")
ACCOUNT = re.compile(r"[A-Za-z0-9][A-Za-z0-9-]{0,38}\Z")
FILE = re.compile(r"[A-Za-z0-9_.-]{1,96}\.dll\Z", re.IGNORECASE)
RELEASE_PART = re.compile(r"[A-Za-z0-9_.-]{1,120}\Z")
RESERVED_NAMES = re.compile(r"CON|PRN|AUX|NUL|COM[1-9]|LPT[1-9]", re.IGNORECASE)
HEADERS = ("模组 ID", "模组名称", "版本", "简介", "兼容的游戏版本", "许可证", "依赖", "Release ZIP", "发布权限")


class SubmissionError(Exception):
    pass


class RestrictedRedirects(HTTPRedirectHandler):
    def __init__(self, allowed):
        self.allowed = allowed

    def redirect_request(self, request, fp, code, message, headers, new_url):
        parsed = urlsplit(new_url)
        if parsed.scheme != "https" or parsed.hostname not in self.allowed or parsed.port not in (None, 443):
            raise SubmissionError("Release 下载跳转到了不受支持的地址。")
        return super().redirect_request(request, fp, code, message, headers, new_url)


def request_bytes(url, limit, *, method="GET", headers=None, data=None, allowed=None):
    request = Request(url, data=data, method=method, headers={
        "User-Agent": "IFZ-Mod-Repository",
        **(headers or {}),
    })
    with build_opener(RestrictedRedirects(allowed or {API_HOST})).open(request, timeout=18) as response:
        result = response.read(limit + 1)
    if len(result) > limit:
        raise SubmissionError("下载文件超过大小限制。")
    return result


def api(path, method="GET", payload=None, *, authenticated=True):
    headers = {"Accept": "application/vnd.github+json", "X-GitHub-Api-Version": "2022-11-28"}
    if authenticated:
        headers["Authorization"] = "Bearer " + os.environ["GH_TOKEN"]
    data = None
    if payload is not None:
        headers["Content-Type"] = "application/json"
        data = json.dumps(payload, ensure_ascii=False).encode("utf-8")
    return json.loads(request_bytes(
        "https://" + API_HOST + path, 3 * MAX_CATALOG,
        method=method, headers=headers, data=data, allowed={API_HOST}
    ))


def form_fields(body):
    heading = re.compile(r"^### ([^\r\n]+)\r?$", re.MULTILINE)
    matches = list(heading.finditer(body))
    values = {}
    for i, match in enumerate(matches):
        name = match.group(1).strip()
        if name not in HEADERS:
            continue
        if name in values:
            raise SubmissionError("投稿表单包含重复字段。")
        end = matches[i + 1].start() if i + 1 < len(matches) else len(body)
        value = body[match.end():end].strip()
        values[name] = "" if value == "_No response_" else value
    for key in HEADERS:
        if key != "依赖" and not values.get(key):
            raise SubmissionError("请完整填写投稿表单。")
    if not re.search(r"(?im)^- \[x\] 我有权发布此 ZIP 中的内容。\s*$", values["发布权限"]):
        raise SubmissionError("请确认 ZIP 内资源的发布权限。")
    return values


def bounded_text(fields, key, maximum):
    value = fields[key]
    if len(value) > maximum or any(ord(ch) < 32 and ch not in "\r\n\t" for ch in value):
        raise SubmissionError(f"「{key}」的长度或格式无效。")
    return value


def parse_version(value):
    if not re.fullmatch(r"[0-9]+(?:\.[0-9]+){1,3}", value) or len(value) > 24:
        raise SubmissionError("版本必须使用数字和小数点，例如 1.0.0。")
    parts = tuple(int(part) for part in value.split("."))
    if any(part > 2_147_483_647 for part in parts):
        raise SubmissionError("版本号超出范围。")
    return parts + (0,) * (4 - len(parts))


def release_asset(url, author):
    uri = urlsplit(url)
    sections = [unquote(p) for p in uri.path.split("/") if p]
    if (
        uri.scheme != "https" or uri.netloc.lower() != "github.com" or uri.query or uri.fragment or
        len(sections) != 6 or sections[2:4] != ["releases", "download"] or
        not ACCOUNT.fullmatch(sections[0]) or sections[0].lower() != author or
        not all(RELEASE_PART.fullmatch(p) and p not in (".", "..") for p in (sections[1], sections[4], sections[5])) or
        not sections[5].lower().endswith(".zip")
    ):
        raise SubmissionError("请填写你自己账号下公开 GitHub Release 的 ZIP 附件直链。")
    owner, repo, _, _, tag, name = sections
    detail = api(f"/repos/{owner}/{repo}/releases/tags/{quote(tag, safe='')}", authenticated=False)
    candidates = [a for a in detail.get("assets", []) if a.get("name") == name and a.get("state") == "uploaded"]
    if detail.get("draft") or len(candidates) != 1 or not 0 < candidates[0]["size"] <= MAX_PACKAGE:
        raise SubmissionError("Release ZIP 不存在、尚未发布，或超过 24 MiB。")
    expected = f"https://github.com/{owner.lower()}/{repo.lower()}/releases/download/{tag}/{name}"
    candidate = candidates[0]["browser_download_url"]
    canonical = urlsplit(candidate)
    path = canonical.path.split("/")
    if (
        canonical.scheme != "https" or canonical.netloc.lower() != "github.com" or canonical.query or
        canonical.fragment or len(path) != 7 or
        f"https://github.com/{path[1].lower()}/{path[2].lower()}/" + unquote("/".join(path[3:])) != expected
    ):
        raise SubmissionError("Release 返回了不匹配的下载地址。")
    return candidate, f"https://github.com/{owner}/{repo}", candidates[0].get("digest")


def is_managed_dll(data):
    if len(data) < 96 or data[:2] != b"MZ":
        return False
    pe, = struct.unpack_from("<I", data, 0x3C)
    if pe + 26 > len(data) or data[pe:pe + 4] != b"PE\0\0":
        return False
    optional_size, characteristics, magic = struct.unpack_from("<HHH", data, pe + 20)
    offsets = {0x10B: 96, 0x20B: 112}
    if not characteristics & 0x2000 or magic not in offsets:
        return False
    cli = offsets[magic] + 14 * 8
    if optional_size < cli + 8 or len(data) < pe + 24 + cli + 8:
        return False
    address, size = struct.unpack_from("<II", data, pe + 24 + cli)
    return address != 0 and size >= 48


def extract_dll(data):
    try:
        with ZipFile(io.BytesIO(data)) as archive:
            entries = archive.infolist()
            if len(entries) != 1:
                raise SubmissionError("ZIP 必须只包含一个根目录 DLL。")
            item = entries[0]
            name = item.filename
            if (
                not FILE.fullmatch(name) or RESERVED_NAMES.fullmatch(name.split(".")[0]) or
                item.flag_bits & 1 or stat.S_ISLNK(item.external_attr >> 16) or
                not 0 < item.file_size <= MAX_PACKAGE
            ):
                raise SubmissionError("ZIP 内的 DLL 名称、类型或大小无效。")
            with archive.open(item) as stream:
                dll = stream.read(MAX_PACKAGE + 1)
            if len(dll) > MAX_PACKAGE or not is_managed_dll(dll):
                raise SubmissionError("ZIP 必须包含有效的托管 DLL。")
            return name, hashlib.sha256(dll).hexdigest()
    except (BadZipFile, RuntimeError, NotImplementedError) as error:
        raise SubmissionError("无法读取 ZIP。") from error


def validate_submission(issue):
    author = issue["user"]["login"].lower()
    if issue["user"].get("type") != "User" or not ACCOUNT.fullmatch(author):
        raise SubmissionError("请使用个人 GitHub 账号投稿。")
    values = form_fields(issue.get("body") or "")
    slug = bounded_text(values, "模组 ID", 32)
    if not SLUG.fullmatch(slug) or len(author) + len(slug) + 2 > 64:
        raise SubmissionError("模组 ID 必须用小写字母、数字或短横线，且命名空间总长不超过 64。")
    version = bounded_text(values, "版本", 24)
    parse_version(version)
    title = bounded_text(values, "模组名称", 80)
    description = bounded_text(values, "简介", 500)
    game = bounded_text(values, "兼容的游戏版本", 140)
    license_name = bounded_text(values, "许可证", 80)
    dependencies = list(dict.fromkeys(
        item.strip().lower() for item in values.get("依赖", "").split(",") if item.strip()
    ))
    if len(dependencies) > 12 or any(not re.fullmatch(r"[a-z0-9_-]{1,64}", d) for d in dependencies):
        raise SubmissionError("依赖必须填写目录中的完整模组 ID，以英文逗号分隔。")
    download, source, digest = release_asset(bounded_text(values, "Release ZIP", 450), author)
    data = request_bytes(download, MAX_PACKAGE, allowed=ASSET_HOSTS)
    zip_hash = hashlib.sha256(data).hexdigest()
    if digest and digest.lower() != "sha256:" + zip_hash:
        raise SubmissionError("ZIP 与 GitHub Release 记录的校验值不一致。")
    dll, dll_hash = extract_dll(data)
    return slug, {
        "id": f"{author}--{slug}", "title": title, "description": description, "version": version,
        "folder": f"{author}--{slug}", "file": dll, "author": author, "gameVersion": game,
        "loader": "BepInEx 5", "dependencies": dependencies, "license": license_name,
        "sourceUrl": source, "downloadUrl": download, "sha256": zip_hash, "dllSha256": dll_hash,
        "submissionUrl": issue["html_url"],
    }


def apply_submission(catalog, slug, candidate):
    if catalog.get("schemaVersion") != 1 or not isinstance(catalog.get("mods"), list):
        raise SubmissionError("仓库目录格式不受支持。")
    mods = catalog["mods"]
    candidate = dict(candidate)
    old = next((entry for entry in mods if entry["id"].lower() == candidate["id"]), None)
    if old is None:
        old = next((entry for entry in mods if entry["id"].lower() == slug and
                    entry["author"].lower() == candidate["author"]), None)
    if old is not None:
        if old["author"].lower() != candidate["author"]:
            raise SubmissionError("此模组 ID 已属于其他作者。")
        if old["file"] != candidate["file"]:
            raise SubmissionError("更新必须沿用已登记的 DLL 文件名。")
        previous = parse_version(old["version"])
        coming = parse_version(candidate["version"])
        same_asset = same_asset_as(old, candidate)
        if coming < previous or (coming == previous and not same_asset):
            raise SubmissionError("新 ZIP 必须使用比目录中更高的版本号。")
        candidate.update(id=old["id"], folder=old["folder"], file=old["file"])
        if same_asset:
            candidate["sourceUrl"] = old["sourceUrl"]
    by_id = {entry["id"].lower(): entry for entry in mods}
    pending = list(candidate["dependencies"])
    seen = set()
    while pending:
        dep = pending.pop()
        if dep == candidate["id"].lower():
            raise SubmissionError("依赖关系不能形成循环。")
        if dep in seen:
            continue
        if dep not in by_id:
            raise SubmissionError("依赖中存在尚未上架的模组。")
        seen.add(dep)
        pending.extend(x.lower() for x in by_id[dep].get("dependencies", []))
    target = (candidate["folder"].lower(), candidate["file"].lower())
    for entry in mods:
        if entry is not old and (entry["folder"].lower(), entry["file"].lower()) == target:
            raise SubmissionError("安装路径与目录中其他模组冲突。")
    if old is None:
        mods.append(candidate)
    elif candidate != old:
        mods[mods.index(old)] = candidate
    return candidate


def same_asset_as(previous, current):
    return all(previous.get(key) == current.get(key) for key in ("downloadUrl", "sha256", "dllSha256"))


def publish(repo, issue, slug, candidate):
    path = f"/repos/{repo}/contents/catalog.json"
    for attempt in range(5):
        resource = api(path + "?ref=main")
        before = base64.b64decode(resource["content"])
        catalog = json.loads(before.decode("utf-8-sig"))
        entry = apply_submission(catalog, slug, candidate)
        after = (json.dumps(catalog, ensure_ascii=False, indent=2) + "\n").encode("utf-8")
        if len(after) > MAX_CATALOG:
            raise SubmissionError("目录已达到大小上限。")
        if after == before:
            return entry
        try:
            api(path, "PUT", {
                "branch": "main",
                "message": f"Register {entry['id']} {entry['version']} (#{issue['number']})",
                "content": base64.b64encode(after).decode("ascii"),
                "sha": resource["sha"],
            })
            return entry
        except HTTPError as error:
            if error.code not in (409, 422) or attempt == 4:
                raise
            time.sleep(1 + attempt)
    raise SubmissionError("目录同时收到其他更新，请重新打开投稿重试。")


def main():
    event = json.loads(Path(os.environ["GITHUB_EVENT_PATH"]).read_text(encoding="utf-8"))
    issue = event["issue"]
    repo = os.environ["GITHUB_REPOSITORY"]
    endpoint = f"/repos/{repo}/issues/{int(issue['number'])}"
    if issue.get("state") != "open" or not issue.get("title", "").startswith("[MOD]"):
        return
    try:
        slug, candidate = validate_submission(issue)
        result = publish(repo, issue, slug, candidate)
    except SubmissionError as error:
        api(endpoint + "/comments", "POST", {"body": f"自动收录未通过：{error} 修改本 Issue 可重试。"})
        return
    except (HTTPError, URLError, TimeoutError) as error:
        code = getattr(error, "code", "连接失败")
        api(endpoint + "/comments", "POST", {"body": f"暂时无法读取 Release 或更新目录（{code}）。请确认附件已公开后重试。"})
        raise
    api(endpoint + "/comments", "POST", {
        "body": f"已自动上架 `{result['id']}` 版本 `{result['version']}`。在 IFZ Mod Hub 的社区仓库刷新即可看到。",
    })
    api(endpoint, "PATCH", {"state": "closed", "state_reason": "completed"})


if __name__ == "__main__":
    main()


