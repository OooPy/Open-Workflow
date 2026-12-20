#target photoshop
// Read-only layer inventory. Does not save or close any document.
(function () {
    if (app.documents.length === 0) {
        alert("请先打开需要检查的 PSD 文件。");
        return;
    }
    var doc = app.activeDocument;
    var textCount = 0;
    var smartCount = 0;
    var ids = {};
    var unlabelled = 0;

    function walk(group) {
        for (var i = 0; i < group.layers.length; i++) {
            var layer = group.layers[i];
            if (layer.typename === "LayerSet") {
                walk(layer);
            } else if (layer.kind === LayerKind.TEXT) {
                textCount++;
            } else if (layer.kind === LayerKind.SMARTOBJECT) {
                smartCount++;
                var match = layer.name.match(/^P\d+_S\d+/);
                if (match) {
                    ids[match[0]] = (ids[match[0]] || 0) + 1;
                } else {
                    unlabelled++;
                }
            }
        }
    }
    walk(doc);
    var lines = ["文字图层 " + textCount, "智能对象 " + smartCount, "无槽位编号 " + unlabelled];
    for (var id in ids) {
        if (ids.hasOwnProperty(id)) {
            lines.push(id + " × " + ids[id] + (ids[id] > 1 ? "  请查重" : ""));
        }
    }
    lines.push("请逐项对照执行单，并在副本中验证文字和图片可编辑性。");
    alert(lines.join("\n"));
})();
