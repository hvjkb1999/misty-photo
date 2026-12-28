# 在 Photoshop 里接着改

只在工具列表里有 Photoshop 工具（名字里带 `photoshop_ping`、`photoshop_execute_script` 等，来自 photoshop-mcp 插件）时使用。没有就跳过，直接交付 JPG 和 PSD，不要让用户去装插件，除非他问。

## 打开

1. `photoshop_ping`。提示没有运行：请用户打开 Photoshop，等启动完再试。提示暂存盘已满：请用户清出磁盘空间并重启 Photoshop，然后先交付 JPG 和 PSD。
2. 用 `--psd` 出图。Photoshop 只能打开**用户电脑上**的文件：脚本跑在云端时，先把 PSD 存进用户已连接的文件夹，再用那个路径。
3. `photoshop_open_image` 打开 PSD，记下返回的文档 id，后面每次调用都带上。用户可能还开着别的文件，不要动它们。
4. `photoshop_get_layers` 核对图层：原图、主体（…）、天空、远处的雾（…）、雾光包边、前景飘雾（…）、整体色调。再用 `photoshop_get_preview` 看一眼，和 JPG 对得上才继续。

## 用户的话对应哪一层

| 用户说 | 改什么 |
|---|---|
| 雾淡一点、浓一点 | 「远处的雾」不透明度；近处的雾改「前景飘雾」 |
| 某一处雾太浓（比如主楼看不清） | 用下面的 `localFog` 只改这一处的蒙版 |
| 边缘像抠的 | 提高「雾光包边」不透明度，或在边缘处用 `localFog` 加一点前景雾 |
| 颜色太重 | 「整体色调」不透明度 |
| 想要回原来的云 | 降低「天空」不透明度 |
| 加柔焦 | 用下面的 `softFocus` |

不透明度的初始值都是 100，所以只能往下减。想更浓，就改脚本参数重新出图（如 `--set back=.8`），不要在 Photoshop 里硬叠。

每改一处就用 `photoshop_get_preview` 看结果，再告诉用户改了什么。

## 脚本

用 `photoshop_execute_script` 运行，坐标是 0 到 1 的比例。先放公用函数，再写调用，最后要有 `return`。

```javascript
function T(s) { return charIDToTypeID(s); }
function layer(d, name) {
  for (var i = 0; i < d.layers.length; i++) if (d.layers[i].name.indexOf(name) === 0) return d.layers[i];
  throw new Error('找不到图层 ' + name);
}
function channel(which) {
  var r = new ActionReference(), a = new ActionDescriptor();
  r.putEnumerated(T('Chnl'), T('Chnl'), T(which)); a.putReference(T('null'), r); a.putBoolean(T('MkVs'), false);
  executeAction(T('slct'), a, DialogModes.NO);
}
// 只改一处的雾。pts 是多边形，amount 1 到 100，add 为 true 加雾、false 减雾，feather 占图宽的比例
function localFog(d, name, pts, amount, add, feather) {
  var u = app.preferences.rulerUnits; app.preferences.rulerUnits = Units.PIXELS;
  try {
    var w = d.width.as('px'), h = d.height.as('px'), p = [], c = new SolidColor(), v = add ? 255 : 0;
    for (var i = 0; i < pts.length; i++) p.push([Math.round(pts[i][0] * w), Math.round(pts[i][1] * h)]);
    c.rgb.red = c.rgb.green = c.rgb.blue = v;
    d.activeLayer = layer(d, name); channel('Msk ');
    d.selection.select(p, SelectionType.REPLACE, Math.min(250, Math.round((feather || 0.03) * w)), true);
    d.selection.fill(c, ColorBlendMode.NORMAL, amount); d.selection.deselect(); channel('RGB ');
  } finally { app.preferences.rulerUnits = u; }
}
// 柔焦：合并可见层到新图层，模糊后滤色叠加
function softFocus(d, percent) {
  d.selection.selectAll(); d.selection.copy(true); d.activeLayer = d.layers[0]; var l = d.paste(); l.name = '柔焦';
  l.applyGaussianBlur(Math.min(250, d.width.as('px') * 0.012)); l.blendMode = BlendMode.SCREEN; l.opacity = percent;
}
```

例子：主楼那一块的雾减掉四成，远处整体再淡一点。

```javascript
var d = app.activeDocument;
localFog(d, '远处的雾', [[0.34, 0.3], [0.5, 0.3], [0.52, 0.66], [0.32, 0.66]], 40, false, 0.04);
layer(d, '远处的雾').opacity = 85;
return 'ok';
```

## 保存

- 不覆盖原图，也不覆盖脚本生成的 PSD。另存为 `原名_迷雾_PS.psd`：

```javascript
var d = app.activeDocument, base = d.path.fsName + '/' + d.name.replace(/\.[^.]+$/, '') + '_PS';
var o = new PhotoshopSaveOptions(); o.layers = true; d.saveAs(new File(base + '.psd'), o, true);
var j = new JPEGSaveOptions(); j.quality = 12; j.embedColorProfile = true; d.saveAs(new File(base + '.jpg'), j, true);
return base;
```

- 原尺寸 PSD 约 200 MB，Photoshop 的暂存盘最好有 20 GB 以上空闲。空间不够时，用 `--max 3000` 出一份小的在 Photoshop 里试，最终版仍用脚本按原尺寸出。
- 关闭文档前先问用户；他手动改过的内容不能丢。
