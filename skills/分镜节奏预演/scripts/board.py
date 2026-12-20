"""Check shot dependencies independently of the playback order."""

from graphlib import CycleError, TopologicalSorter


def need(condition, message):
    if not condition:
        raise ValueError(message)


def _graph(shots, trials, mode):
    by_id = {s["id"]: s for s in shots}
    need(len(by_id) == len(shots), "镜号重复")
    live = {s["id"] for s in shots if s["method"] == "live"}
    ai = set(by_id) - live
    need(
        mode == "live"
        and (not ai)
        or (mode == "ai" and (not live))
        or (mode == "hybrid" and ai and live),
        "镜头类型与建片类型不一致",
    )
    need(
        isinstance(trials, list)
        and set(trials) <= ai
        and (len(trials) == len(set(trials))),
        "试片只能选本片的生成镜头",
    )
    for shot in shots:
        deps = set(shot["depends_on"])
        need(deps <= set(by_id), "依赖指向不存在的镜号")
        if shot["method"] == "extend":
            need(deps <= ai, "延续镜头须使用 Flow 上游结果")
    try:
        order = list(
            TopologicalSorter(
                {k: v["depends_on"] for k, v in by_id.items()}
            ).static_order()
        )
    except CycleError as exc:
        raise ValueError("镜头依赖成环") from exc
    required = set(trials)
    for sid in reversed(order):
        if sid in required:
            required.update(by_id[sid]["depends_on"])
    need(required - live <= set(trials), "试片需包含其依赖的生成镜头")
    return order


def prepare(data):
    need(isinstance(data, dict), "分镜须为对象")
    shots = data.get("shots")
    need(isinstance(shots, list) and shots, "分镜不能为空")
    clean = []
    for shot in shots:
        need(isinstance(shot, dict), "镜头须为对象")
        sid = shot.get("id")
        need(isinstance(sid, str) and sid.strip(), "镜号须为非空文本")
        method = shot.get("method")
        need(method in ("still", "pair", "live"), "未知预演方式")
        duration = shot.get("duration_ms")
        need(type(duration) is int and duration > 0, "镜头时长须为正整数毫秒")
        deps = shot.get("depends_on", [])
        need(
            isinstance(deps, list) and all(isinstance(s, str) for s in deps),
            "依赖必须是镜号数组",
        )
        start = shot.get("in_ms", 0)
        need(
            type(start) is int and start >= 0 and (method == "live" or start == 0),
            "仅视频允许非负入点",
        )
        files = shot.get("files")
        need(
            isinstance(files, list) and len(files) == (2 if method == "pair" else 1),
            "镜头文件数量不正确",
        )
        need(
            all(isinstance(name, str) and name.strip() for name in files),
            "文件名不能为空",
        )
        clean.append(
            {
                "id": sid,
                "method": method,
                "duration_ms": duration,
                "depends_on": deps,
                "in_ms": start,
                "preview": files[0],
                "uploads": files,
            }
        )
    # Dependency checking distinguishes filmed clips from reference images.
    filmed = sum(s["method"] == "live" for s in clean)
    mode = "live" if filmed == len(clean) else ("hybrid" if filmed else "ai")
    return clean, _graph(clean, [], mode)
