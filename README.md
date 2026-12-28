# 迷雾照片 · misty-photo

给任何照片加电影感的雾，再统一调色。城市天际线、街道、夜景、山、树林、建筑、人像都可以。自动识别近景、中景、远景和天空，远处雾浓、近处清楚。

起点是一张米兰大教堂的照片，后来做成了通用工具。全程在自己的电脑上处理，照片不会上传。

## 三种用法

### 1. 网页工具“迷雾工坊”：自己动手调

双击 `assets/mist-studio.html`，用 Chrome、Edge 或新版 Safari 打开，点“打开照片”。不用安装，不用联网。

- `assets` 里的几个文件要放在一起，单独拿走网页文件会没有自动识别。
- **雾**：6 种样子，再细调浓淡、高低、疏密和方向。
- **远近**：自动判断不准时，用智能画笔、普通画笔或套索修正。
- **色调**：暖橙晨雾、金色日出、粉紫暮色、冷蓝清晨、青灰山林、银灰。
- **导出**：原图尺寸的 JPG（保留拍摄信息）、PNG，或带蒙版的分层 PSD。

### 2. Python 脚本：直接出图

第一次先在 PyCharm 终端运行 `pip install -r requirements.txt`，然后：

```
python scripts/fog.py 照片.jpg --style 弥漫晨雾 --tone warm --psd
```

在 PyCharm 里也可以把 `照片.jpg --style 弥漫晨雾 --tone warm --psd` 填进运行配置的“参数”，直接点运行。成片保存为 `原名_迷雾.jpg`，不覆盖原图。

- `--style`：弥漫晨雾、低处平流、浓雾、薄纱、一缕轻烟、只留空气感
- `--tone`：warm、gold、rose、cold、pine、gray
- `--preview-layers`：先看自动分层对不对
- `--max 1600`：先出小图试效果

全部参数和修分层的方法见 [SKILL.md](SKILL.md)。

### 3. 交给 Claude

把仓库地址和照片发给 Claude，说“用 misty-photo 给这张照片加雾”。它会按 `SKILL.md` 看照片、修分层、出图、放大检查；电脑上连着 Photoshop 时，还能直接在里面改图层。

想装成技能：运行 `工具/打包技能.py`，会生成 `misty-photo.skill`，在 Claude 里保存即可。

## 文件

```
SKILL.md                    给 Claude 的完整工作说明和参数表
scripts/fog.py              加雾脚本
assets/mist-studio.html     网页工具“迷雾工坊”
assets/depth-1.js … 4.js    深度识别模型和运行库（约 24 MB）
references/photoshop.md     在 Photoshop 里接着改的方法
工具/打包技能.py              打包成 .skill
THIRD_PARTY_LICENSES.txt    第三方组件和字体的许可证
```

RAW 要先转成 JPG 或 PNG。

## 第三方内容

MiDaS v2.1 small（MIT）、ONNX Runtime Web 1.17.3（MIT）、马善政毛笔楷书和站酷小薇字体（SIL OFL 1.1）。

网页里内嵌了一张缩小的米兰大教堂照片作为示例。如果以后把仓库改成公开，这张照片也会一起公开。
