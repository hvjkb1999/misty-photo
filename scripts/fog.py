"""给照片加雾：分层 + 雾 + 调色，输出 JPG 和（可选）分层 PSD。只依赖 numpy 和 opencv-python。

用法示例
  python fog.py photo.jpg --preview-layers            只看自动分层对不对
  python fog.py photo.jpg --regions regions.json --tone warm --style 弥漫晨雾 --psd
坐标都是 0 到 1 的比例，(0,0) 在左上角。
"""
import argparse, base64, gzip, json, struct, sys
from pathlib import Path
import cv2
import numpy as np

F = np.float32
DEFAULT = dict(back=.62, mid=.5, front=.42, wrap=.6, top=.27, base=.66, spread=.9, turb=.55, scale=1., dir=-8., seed=7,
               cx=.36, cy=.58, lum=1., tone_amount=1., contrast=0., sky_clean=1., light=.6, lx=.3, ly=.43,
               clarity=.35, far_dark=.8, desat=.62, glow=.35, grain=.25)
STYLES = {
    "弥漫晨雾": {},
    "低处平流": dict(back=.8, mid=.55, front=.5, wrap=.5, top=.5, base=.72, spread=1, turb=.45, scale=1.5, dir=-3),
    "浓雾": dict(back=.95, mid=.85, front=.62, wrap=.85, top=.05, base=.55, spread=1, turb=.3, scale=1.4, dir=-6),
    "薄纱": dict(back=.34, mid=.22, front=.2, wrap=.45, top=.15, base=.8, spread=1, turb=.35, scale=1.6, dir=-10),
    "一缕轻烟": dict(back=.85, mid=.7, front=.5, wrap=.55, top=.3, base=.6, spread=.12, turb=.8, scale=.7, dir=-24),
    "只留空气感": dict(back=.42, mid=.3, front=0, wrap=.5, top=0, base=.7, spread=1, turb=.1, scale=1.8, dir=0)}
KX = [0, 48, 110, 180, 214, 255]
TONES = {  # R、G、B 三条曲线
    "warm": ([19, 82, 160, 229, 253, 255], [11, 56, 104, 164, 207, 240], [6, 36, 63, 121, 160, 206]),
    "gold": ([20, 86, 166, 236, 255, 255], [12, 62, 122, 190, 226, 248], [4, 30, 56, 104, 150, 210]),
    "rose": ([22, 78, 148, 220, 246, 255], [14, 48, 94, 158, 200, 238], [26, 66, 112, 170, 206, 240]),
    "cold": ([10, 40, 92, 162, 198, 238], [16, 54, 110, 180, 213, 244], [28, 74, 134, 202, 228, 250]),
    "pine": ([12, 44, 98, 170, 206, 242], [18, 60, 118, 188, 218, 246], [16, 56, 108, 176, 206, 236]),
    "gray": ([14, 50, 110, 182, 215, 250], [14, 50, 109, 180, 213, 248], [15, 51, 108, 178, 210, 245])}
LAYERS = {"near": 0., "mid": .45, "far": 1.}


def ss(a, b, x):
    t = np.clip((x - a) / (b - a), 0, 1)
    return t * t * (3 - 2 * t)


def imread(p):
    im = cv2.imdecode(np.fromfile(str(p), np.uint8), cv2.IMREAD_COLOR)  # 会按 EXIF 转正；支持中文路径
    if im is None:
        sys.exit(f"打不开 {p}：请用 JPG、PNG 或 WebP，RAW 要先转成 JPG。")
    return im[:, :, ::-1].copy()


def source_meta(p):
    """原图 JPG 的 EXIF 段和 dpi，导出时放回去。"""
    b = Path(p).read_bytes(); exif, dpi, i = None, 0, 2
    if b[:2] != b"\xff\xd8": return exif, dpi
    while i + 4 < len(b) and b[i] == 0xFF and b[i + 1] != 0xDA:
        n = struct.unpack(">H", b[i + 2:i + 4])[0]
        if b[i + 1] == 0xE0 and b[i + 4:i + 8] == b"JFIF" and b[i + 11] == 1: dpi = struct.unpack(">H", b[i + 12:i + 14])[0]
        if b[i + 1] == 0xE1 and b[i + 4:i + 8] == b"Exif" and exif is None: exif = b[i:i + 2 + n]
        i += 2 + n
    return exif, dpi


def fix_exif(seg, w, h):
    """方向改回正常（像素已经转正），更新宽高，去掉旧缩略图。"""
    e = bytearray(seg); o = 10; E = "<" if e[o:o + 2] == b"II" else ">"
    g = lambda f, q: struct.unpack_from(E + f, e, o + q)[0]

    def walk(q):
        sub, n = 0, g("H", q)
        for t in range(q + 2, q + 2 + n * 12, 12):
            tag = g("H", t); val = {0x112: 1, 0x100: w, 0xA002: w, 0x101: h, 0xA003: h}.get(tag)
            if val is not None: struct.pack_into(E + ("H" if g("H", t + 2) == 3 else "I"), e, o + t + 8, val)
            if tag == 0x8769: sub = g("I", t + 8)
        return sub, q + 2 + n * 12
    sub, end = walk(g("I", 4)); struct.pack_into(E + "I", e, o + end, 0)
    if sub: walk(sub)
    return bytes(e)


def imwrite(p, rgb, q=95, meta=None):
    a = [cv2.IMWRITE_JPEG_QUALITY, q] + ([cv2.IMWRITE_JPEG_SAMPLING_FACTOR, cv2.IMWRITE_JPEG_SAMPLING_FACTOR_444] if q >= 98 else [])
    jpg = Path(p).suffix.lower() in (".jpg", ".jpeg"); ok, b = cv2.imencode(Path(p).suffix, rgb[:, :, ::-1], a if jpg else []); b = bytearray(b.tobytes())
    if jpg and meta:
        exif, dpi = meta; at = 2
        if b[2:4] == b"\xff\xe0":
            at = 4 + struct.unpack(">H", b[4:6])[0]
            if dpi: b[13] = 1; b[14:18] = struct.pack(">HH", dpi, dpi)
        if exif:
            try: b[at:at] = fix_exif(exif, rgb.shape[1], rgb.shape[0])
            except struct.error: pass
    Path(p).write_bytes(b)


def lut(tone, amount, contrast):
    x = np.arange(256) / 255.
    x = np.clip(x + contrast * .55 * (x - .5) * (1 - np.abs(2 * x - 1)), 0, 1) * 255
    n = len(KX)                                         # 自然三次样条，和 Photoshop 曲线一致
    A, rhs = np.eye(n), np.zeros((n, 3)); Y = np.array(TONES[tone], float).T; X = np.array(KX, float); h = np.diff(X)
    for i in range(1, n - 1):
        A[i, i - 1], A[i, i], A[i, i + 1] = h[i - 1], 2 * (h[i - 1] + h[i]), h[i]
        rhs[i] = 6 * ((Y[i + 1] - Y[i]) / h[i] - (Y[i] - Y[i - 1]) / h[i - 1])
    M = np.linalg.solve(A, rhs); k = np.clip(np.searchsorted(X, x, side="right") - 1, 0, n - 2)
    p = ((X[k + 1] - x) / h[k])[:, None]; q = 1 - p; hh = (h[k] ** 2 / 6)[:, None]
    y = p * Y[k] + q * Y[k + 1] + ((p ** 3 - p) * M[k] + (q ** 3 - q) * M[k + 1]) * hh
    return np.clip(np.round(x[:, None] * (1 - amount) + np.clip(y, 0, 255) * amount), 0, 255).astype(np.uint8)


# ---------- 分层 ----------
def auto_layers(im):
    """后备：没有深度模型时，靠颜色、纹理和空气透视猜一个起点。"""
    h, w = im.shape[:2]; f = im.astype(F); g = cv2.cvtColor(im, cv2.COLOR_RGB2GRAY).astype(F) / 255
    var = cv2.blur(g * g, (7, 7)) - cv2.blur(g, (7, 7)) ** 2
    r, gr, b = f[..., 0], f[..., 1], f[..., 2]; mx, mn = f.max(2), f.min(2); sat = (mx - mn) / np.maximum(mx, 1); l = g * 255
    blue = (b > r + 14) & (b >= gr - 4) & (l > 62)
    cand = (blue & (var < .006)) | ((var < .0016) & (l > 120) & ((sat < .35) | ((r > gr) & (gr > b) & (l > 135))))
    _, lab = cv2.connectedComponents(cand.astype(np.uint8), connectivity=4)
    top = np.unique(lab[:max(2, h // 50)]); sky = np.isin(lab, top[top > 0]) & cand
    if sky.mean() > .02:
        sky |= blue & (b > 150) & (b - r > 34)
        ref = np.where(sky[..., None], f, 0)
        for _ in range(6):                              # 沿颜色长到轮廓边，碰到景物就停
            for dy, dx in ((0, 1), (0, -1), (1, 0), (-1, 0)):
                M = F([[1, 0, dx], [0, 1, dy]]); s2 = cv2.warpAffine(sky.astype(np.uint8), M, (w, h)); r2 = cv2.warpAffine(ref, M, (w, h))
                d = np.abs(r2 - f).sum(2) + 1.5 * np.abs((r2[..., 0] - r2[..., 2]) - (r - b))
                add = (s2 > 0) & ~sky & (d < 44); sky |= add; ref[add] = r2[add]
        n, lab, st, _ = cv2.connectedComponentsWithStats((~sky).astype(np.uint8), connectivity=4)
        for i in range(1, n):                           # 天空里的小碎块并回天空
            x, y, bw, bh, a = st[i]
            if a < .0015 * h * w and x > 0 and y > 0 and x + bw < w and y + bh < h:
                sky[lab == i] = True
    else:
        sky[:] = False
    wt = (~cv2.dilate(sky.astype(np.uint8), np.ones((5, 5))).astype(bool)).astype(F); wt = np.where(wt > 0, 1, np.where(sky, 0, .002)).astype(F)
    k = 2 * max(4, int(w * .014)) + 1; dark = cv2.blur(mn / 255 * wt, (k, k)) / np.maximum(cv2.blur(wt, (k, k)), 1e-6)
    v = dark[~sky] if (~sky).any() else dark.ravel(); lo, hi = np.percentile(v, 12), np.percentile(v, 94)
    t = np.clip((dark - lo) / (hi - lo + .02), 0, 1); u = 1 - np.clip((np.linspace(0, 1, h, dtype=F)[:, None] - .42) / .55, 0, 1)
    return sky.astype(F), np.clip((t * .75 + u * .35 - .18) * 1.25, 0, 1).astype(F)


NET = None


def disparity(im):
    """深度模型在 assets/depth-1.js 到 depth-4.js 里（和网页版共用一份），用 OpenCV 运行，不需要别的库。"""
    global NET
    if NET is None:
        D = Path(__file__).resolve().parent.parent / "assets"; t = (D / "depth-1.js").read_text(encoding="utf-8"); K = json.loads(t[t.rindex("window.DEPTH_PACK=") + 18:].strip().rstrip(";"))
        K["weights"] = "".join((D / f"depth-{k}.js").read_text(encoding="utf-8").split('"')[1] for k in (2, 3, 4))
        un = lambda k: gzip.decompress(base64.b64decode(K[k])); sk, sc, q = un("skel"), np.frombuffer(un("scales"), "<f4"), np.frombuffer(un("weights"), np.int8); out = bytearray(); p = k = w = 0
        for o, c, n in K["segs"]:
            m = o - len(out); out += sk[p:p + m]; p += m
            out += (q[w:w + c * n].reshape(c, n).astype("<f4") * sc[k:k + c, None]).astype("<f4").tobytes(); w += c * n; k += c
        NET = cv2.dnn.readNetFromONNX(np.frombuffer(bytes(out + sk[p:]), np.uint8))
    x = cv2.resize(im, (256, 256), interpolation=cv2.INTER_AREA).astype(F) / 255
    NET.setInput(((x - F([.485, .456, .406])) / F([.229, .224, .225])).transpose(2, 0, 1)[None]); return np.maximum(NET.forward().squeeze(), 0)


def _gf(I, p, r, eps):
    B = lambda a: cv2.blur(a, (2 * r + 1,) * 2); mi, mp = B(I), B(p); a = (B(I * p) - mi * mp) / (np.maximum(B(I * I) - mi * mi, 0) + eps); return B(a) * I + B(mp - a * mi)


def smart_layers(im):
    """MiDaS 识别远近，再用颜色和纹理确认天空。返回 sky, depth (0 近 - 1 远)。"""
    h,w=im.shape[:2];n=h*w;g=cv2.cvtColor(im,cv2.COLOR_RGB2GRAY).astype(F)/255
    D=cv2.resize(disparity(im),(w,h),interpolation=cv2.INTER_LINEAR);D=(D/np.percentile(D,95)).astype(F)
    v=np.maximum(cv2.blur(g*g,(7,7))-cv2.blur(g,(7,7))**2,0);R=max(3,w//70)
    conf=((D<.07)&(v<.002)).astype(np.uint8);k,lab,st,_=cv2.connectedComponentsWithStats(conf,connectivity=4)
    ok=[i for i in range(1,k) if st[i][1]<h*.05 or (st[i][4]>.01*n and st[i][1]<h*.5)];conf=np.isin(lab,ok)
    sky=np.zeros((h,w),bool);f=im.astype(F)
    # 真天空：远处那片里绝大部分是平滑的；楼房立面有窗有线，平滑比例低
    e=np.abs(cv2.Sobel(g,cv2.CV_32F,1,0))+np.abs(cv2.Sobel(g,cv2.CV_32F,0,1));fz=(D<.07);K=np.isin(cv2.connectedComponents(fz.astype(np.uint8),connectivity=4)[1],np.unique(cv2.connectedComponents(fz.astype(np.uint8),connectivity=4)[1][:max(2,h//20)][fz[:max(2,h//20)]])) if fz.any() else fz
    sm=(e[K]<.12).mean() if K.any() else 0
    if conf.mean()>.015 and sm>.6:
        q=(im//16).astype(int);ix=q[...,0]*256+q[...,1]*16+q[...,2]
        def H(m):
            c=np.bincount(ix[m],minlength=4096).reshape(16,16,16).astype(F)
            for ax in range(3): c=(np.roll(c,1,ax)+2*c+np.roll(c,-1,ax))/4
            return c.ravel()/max(1,m.sum())
        a,b=H(conf),H(D>.18);pc=(a+1e-6)/(a+b+2e-6);pc=pc[ix].astype(F)
        sc=(1-ss(.08,.3,D))*ss(.15,.6,pc)*(1-.6*ss(.004,.02,v));sky=sc>.42
        ref=np.where(sky[...,None],f,0);lim=(pc>.45)&(D<.75)
        for _ in range(w//8):
            n0=int(sky.sum())
            for dy,dx in((0,1),(0,-1),(1,0),(-1,0)):
                M=F([[1,0,dx],[0,1,dy]]);s2=cv2.warpAffine(sky.astype(np.uint8),M,(w,h),flags=0);r2=cv2.warpAffine(ref,M,(w,h),flags=0)
                add=(s2>0)&~sky&lim&(np.abs(r2-f).sum(2)<np.clip(6+.12*r2.sum(2),8,30));sky|=add;ref[add]=.7*r2[add]+.3*f[add]
            if int(sky.sum())-n0<20: break
        k,lab,st,_=cv2.connectedComponentsWithStats(sky.astype(np.uint8),connectivity=4)
        for i in range(1,k):
            on=lab==i
            if st[i][4]<.0004*n or (st[i][4]<.01*n and st[i][1]>h*.05 and D[on].mean()>.2): sky[on]=False
        k,lab,st,_=cv2.connectedComponentsWithStats((~sky).astype(np.uint8),connectivity=4)
        for i in range(1,k):
            x,y,bw,bh,ar=st[i]
            if ar<.0012*n and x>0 and y>0 and x+bw<w and y+bh<h: sky[lab==i]=True
    # 天空两侧的深度不要互相渗
    ns=(~sky).astype(F);E=np.maximum(D,0)
    r=max(4,w//50);B=lambda a:cv2.blur(a,(2*r+1,)*2);fill=B(E*ns*(E>.02))/np.maximum(B(ns*(E>.02)),1e-4)
    E=np.where(ns>0,np.maximum(E,fill*.55),E).astype(F)
    E=_gf(g,E,max(2,w//120),.0008)
    x=E[~sky] if (~sky).any() else E.ravel();lo,hi=np.percentile(x,3),np.percentile(x,90)
    t=np.clip((E-lo)/(hi-lo+1e-4),0,1);s=np.sort(x[::7]);rk=np.searchsorted(s,E)/len(s)
    d=1-np.clip(.62*t**.75+.38*rk,0,1);d=ss(.08,.92,d)
    return sky.astype(F),d.astype(F)


def fit_photo(im, sky, dep):
    """照着这张照片定光源、雾的高低和明暗。"""
    h, w = sky.shape; g = cv2.cvtColor(im, cv2.COLOR_RGB2GRAY).astype(F) / 255; far = ss(.55, .9, dep) * (1 - sky); o = dict(top=.2, base=.7, cx=.5, cy=.55); tot = far.sum(); clip = lambda v, a, b: float(np.clip(v, a, b))
    if tot > .01 * h * w:
        c = np.cumsum(far.sum(1)) / tot; o["top"] = clip(np.searchsorted(c, .08) / h - .1, 0, .7); o["base"] = clip(np.searchsorted(c, .92) / h + .05, o["top"] + .18, .95)
        o["cx"] = clip((far.sum(0) * np.arange(w)).sum() / tot / w, .1, .9); o["cy"] = clip((far.sum(1) * np.arange(h)).sum() / tot / h + .03, .1, .9)
    has = sky.mean() > .01; m = (sky if has else ss(.6, .9, dep)).astype(F); k = (2 * (w // 14) + 1,) * 2; A, B = cv2.blur(g * m, k), cv2.blur(m, k); v, u = np.mgrid[0:h, 0:w]
    s = np.where(B > .35, A / np.maximum(B, 1e-4) + .02 * B - .22 * ((u / w - .5) ** 2 + ((v / h - .45) * .8) ** 2), -9); y, x = np.unravel_index(s.argmax(), s.shape)
    o["lx"], o["ly"] = clip(x / w, .08, .92), clip(y / h, .08, .9); L = np.median(g[m > .6]) if (m > .6).any() else np.median(g); o["lum"] = round(float(.5 + .5 * ss(.1, .5, L)), 2); o["sky_clean"] = .88
    return o


def apply_regions(im, sky, dep, path):
    """regions.json: [{"layer":"near|mid|far|sky|keep","poly":[[x,y],...],"snap":true,"feather":0.01,"within":"not_sky"}, ...]，后写的盖住先写的。"""
    h, w = im.shape[:2]; keep = np.zeros((h, w), F)
    for r in json.loads(Path(path).read_text(encoding="utf-8")):
        m = np.zeros((h, w), np.uint8); cv2.fillPoly(m, [np.round(np.array(r["poly"]) * [w, h]).astype(np.int32)], 255)
        if r.get("snap"):                               # GrabCut 把粗略多边形收到真实轮廓
            e = max(3, int(w * r.get("margin", .012))); K = cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (2 * e + 1,) * 2)
            gc = np.where(cv2.erode(m, K) > 0, cv2.GC_FGD, np.where(m > 0, cv2.GC_PR_FGD, np.where(cv2.dilate(m, K) > 0, cv2.GC_PR_BGD, cv2.GC_BGD))).astype(np.uint8)
            if (gc == cv2.GC_FGD).any():
                cv2.grabCut(im[:, :, ::-1].copy(), gc, None, np.zeros((1, 65)), np.zeros((1, 65)), 3, cv2.GC_INIT_WITH_MASK)
                m = np.isin(gc, (cv2.GC_FGD, cv2.GC_PR_FGD)).astype(np.uint8) * 255
        on = m > 0
        if r.get("within") == "not_sky": on &= sky < .5  # 只改景物，不碰已识别的天空
        L = r["layer"]
        if L == "keep": keep[on] = 1
        elif L == "sky": sky[on] = 1
        elif L in LAYERS:
            sky[on] = 0; t = on.astype(F)
            if r.get("feather"): t = cv2.GaussianBlur(t, (0, 0), r["feather"] * w)  # 远近慢慢过渡，雾不会突然停住
            dep[:] = dep * (1 - t) + LAYERS[L] * t
        else: sys.exit(f"不认识的 layer：{L}")
    return sky, dep, keep


def guided(I, p, r=3, eps=.0017):
    k = (2 * r + 1,) * 2; B = lambda a: cv2.blur(a, k); mi, mp = B(I), B(p)
    a = (B(I * p) - mi * mp) / (np.maximum(B(I * I) - mi * mi, 0) + eps); return B(a), B(mp - a * mi)


def overlay(im, sky, dep, keep):
    c = lambda *v: np.array(v, F); d = dep[..., None]
    z = np.where(d < .5, c(30, 40, 107) * (1 - 2 * d) + c(230, 82, 51) * 2 * d, c(230, 82, 51) * (2 - 2 * d) + c(255, 204, 64) * (2 * d - 1))
    z = z * (1 - sky[..., None]) + c(89, 199, 235) * sky[..., None]; z = z * (1 - keep[..., None]) + c(255, 51, 191) * keep[..., None]
    g = im.astype(F).mean(2, keepdims=True) / 255; return np.clip(im * .38 + z * (.45 + .75 * g) * .62, 0, 255).astype(np.uint8)


# ---------- 雾 ----------
def noise(w, h, p):
    rng = np.random.default_rng(int(p["seed"])); asp = w / h; Y, X = np.mgrid[0:h, 0:w].astype(F); X = (X / w - .5) * asp; Y = Y / h - .5
    a = np.deg2rad(p["dir"]); X, Y = (np.cos(a) * X + np.sin(a) * Y) / p["scale"], (-np.sin(a) * X + np.cos(a) * Y) / p["scale"]

    def fb(x, y):
        s, amp, n = 0, .5, 0
        for _ in range(6):
            t = rng.random((64, 64)).astype(F); fx, fy = np.floor(x), np.floor(y); u, v = x - fx, y - fy
            u, v = u ** 3 * (u * (u * 6 - 15) + 10), v ** 3 * (v * (v * 6 - 15) + 10); i, j = fx.astype(int) % 64, fy.astype(int) % 64; i1, j1 = (i + 1) % 64, (j + 1) % 64
            s = s + amp * ((t[j, i] * (1 - u) + t[j, i1] * u) * (1 - v) + (t[j1, i] * (1 - u) + t[j1, i1] * u) * v); n += amp; amp *= .47
            x, y = 1.6 * x - 1.2 * y + 7.3, 1.2 * x + 1.6 * y + 7.3
        return s / n
    wx, wy = fb(X * 3, Y * 3) - .5, fb(X * 3 + 9, Y * 3) - .5; X, Y = X + .1 * wx, Y + .1 * wy
    return [ss(.2, .8, fb(X * a, Y * b)).astype(F) for a, b in ((1.7, 5.6), (2.5, 8.5), (1.3, 3.8), (2.1, 6.2))]


def fields(sky, dep, keep, p):
    """低分辨率算雾的四张蒙版：后面的雾、前面的雾、雾光包边、天空亮度。"""
    h, w = sky.shape; v = np.linspace(0, 1, h, dtype=F)[:, None]; u = np.linspace(0, 1, w, dtype=F)[None]; n = noise(w, h, p); T = p["turb"]
    yr = ss(p["top"], max(p["base"], p["top"] + .05), v); blob = 1.5 * np.exp(-((u - p["cx"]) / .2) ** 2 - ((v - p["cy"]) / .13) ** 2)
    k = ss(0, 1, F(p["spread"])); con = blob * (1 - k) + k; mix = lambda a, b, t: a * (1 - t) + b * t
    B = np.clip(p["back"] * (.24 + .76 * yr) * (1 + T * 1.7 * (.6 * n[0] + .4 * n[1] - .5)) * con, 0, 1.2)
    f = p["front"] * (.1 + .9 * yr) * (1 - .3 * ss(.72, 1, v)) * mix(.55, ss(.12, 1, n[3]) * 1.15, min(1, T * 1.5)) * mix(1, .45 + .8 * n[2], T) * con
    sg = ((u - p["lx"]) * w / h / .235) ** 2 + ((v - p["ly"]) / .25) ** 2
    sl = np.minimum(.7 + .21 * p["light"] * np.exp(-sg) + .09 * ss(.08, .68, v) + (n[0] * .5 + n[2] * .5 - .5) * .05 * ss(.2, .65, v) * T, .865) * p["lum"]
    air = sky + (1 - sky) * ss(.15, .9, dep) * mix(.55, 1, np.clip(B * 1.3, 0, 1)); G = lambda s: cv2.GaussianBlur(air.astype(F), (0, 0), max(.5, s * w))
    return B.astype(F), f.astype(F), (p["wrap"] * (.30 * G(.006) + .32 * G(.0277) + .28 * G(.094))).astype(F), sl.astype(F)


BACK, WRAP, FRONT = (205, 203, 195), (175, 172, 160), (192, 190, 181)


def render(im, sky, dep, keep, p, tone, want_layers=False):
    H, W = im.shape[:2]; h, w = sky.shape; Ig = cv2.cvtColor(cv2.resize(im, (w, h), interpolation=cv2.INTER_AREA), cv2.COLOR_RGB2GRAY).astype(F) / 255
    co = [*guided(Ig, sky), *guided(Ig, dep)]; k = 640 / max(h, w); lw, lh = max(8, round(w * k)), max(8, round(h * k)); sm = lambda a: cv2.resize(a, (lw, lh), interpolation=cv2.INTER_AREA)
    fl = fields(sm(sky), sm(dep), sm(keep), p); L = lut(tone, p["tone_amount"], p["contrast"]); rng = np.random.default_rng(3)
    bl = cv2.GaussianBlur(cv2.resize(im, (W // 8, H // 8), interpolation=cv2.INTER_AREA), (0, 0), .019 * W / 8)
    out = np.empty_like(im); lay = {n: np.empty((H, W) + s, np.uint8) for n, s in (("body", (3,)), ("sky", (3,)), ("ms", ()), ("mb", ()), ("mw", ()), ("mf", ()))} if want_layers else None
    ys = np.arange(H, dtype=F)

    def up(a, y0, y1):                                  # 只放大当前这一条，省内存
        hh, ww = a.shape[:2]; mx = np.broadcast_to(((np.arange(W, dtype=F) + .5) * ww / W - .5)[None], (y1 - y0, W)); my = np.broadcast_to(((ys[y0:y1] + .5) * hh / H - .5)[:, None], (y1 - y0, W))
        return cv2.remap(a, mx.copy(), my.copy(), cv2.INTER_LINEAR, borderMode=cv2.BORDER_REPLICATE)
    for y0 in range(0, H, 512):
        y1 = min(H, y0 + 512); a, b_ = max(0, y0 - 2), min(H, y1 + 2); nb = cv2.blur(im[a:b_], (3, 3))[y0 - a:y0 - a + y1 - y0].astype(F) / 255
        c = im[y0:y1].astype(F) / 255; I = c @ F([.299, .587, .114]); sa, sb, da, db = (up(x, y0, y1) for x in co); kp = up(keep, y0, y1)
        s = ss(.12, .88, sa * I + sb); d = np.clip(da * I + db, 0, 1); d = .5 * d + .5 * ss(0, 1, d)
        b = np.clip(c + (c - up(bl, y0, y1).astype(F) / 255) * p["clarity"] * .75 + (c - nb) * p["clarity"] * 1.2, 0, 1)
        m = ((b.max(2) + b.min(2)) / 2)[..., None]; b += (m - b) * (p["desat"] * (1 - .95 * kp))[..., None]; b += (m - b) * (.7 * p["desat"] * d * (1 - kp))[..., None]
        b *= 1 + (F([1.13, 1.04, .8]) - 1) * kp[..., None]; b += (.1 - .38 * b) * (p["far_dark"] * ss(.1, 1, d) * (1 - kp))[..., None]; b = np.clip(b, 0, 1)
        fB, fF, fW, fS = (up(x, y0, y1) for x in fl)
        t = ss(.72, 1, d); far = (d * p["mid"] * 1.4 * (1 - t) + t) * ss(0, .12, d)
        bk = np.clip(fB * far * (1 - .55 * kp), 0, .96) * (1 - s); fr = np.clip(fF * (1 - .6 * s) * (1 - .6 * kp), 0, .85); wr = fW * (1 - s) * (1 - ss(0, .9, d))
        sk = ((c + (I[..., None] - c) * p["desat"]) * .62 + .3 * p["lum"]) * (1 - p["sky_clean"]) + fS[..., None] * p["sky_clean"]; sk = np.clip(sk, 0, 1)
        v = b + (sk - b) * s[..., None]
        for col, al in ((BACK, bk), (WRAP, wr), (FRONT, fr)): v += (F(col) / 255 * p["lum"] - v) * al[..., None]
        v = np.clip(v * 255 + rng.random((y1 - y0, W, 1), dtype=F) - .5, 0, 255).round().astype(np.uint8); out[y0:y1] = np.stack([L[v[..., i], i] for i in range(3)], -1)
        if lay:
            for n, x in (("body", b), ("sky", sk), ("ms", s), ("mb", bk), ("mw", wr), ("mf", fr)): lay[n][y0:y1] = np.clip(x * 255 + .5, 0, 255)
    flat = out.copy() if lay else None
    if p["glow"] > 0:                                   # 柔焦：近处少，远处多
        g = cv2.GaussianBlur(cv2.resize(out, (W // 8, H // 8), interpolation=cv2.INTER_AREA), (0, 0), .012 * W / 8)
        nr = sm((1 - sky) * (1 - ss(0, .9, dep))).astype(F)
        for y0 in range(0, H, 512):
            y1 = min(H, y0 + 512); q = out[y0:y1].astype(F) / 255; G = up(g, y0, y1).astype(F) / 255 * (p["glow"] * .3 * (1 - .75 * up(nr, y0, y1)))[..., None]
            q = 1 - (1 - q) * (1 - G) + (rng.random((y1 - y0, W, 1), dtype=F) + rng.random((y1 - y0, W, 1), dtype=F) - 1) * p["grain"] * .045
            out[y0:y1] = np.clip(q * 255 + .5, 0, 255)
    return out, lay, flat, L


# ---------- PSD ----------
def packbits(a):
    rows = []
    for r in a:
        r = r.tobytes(); n = len(r); o = bytearray(); i = 0; x = np.frombuffer(r, np.uint8)
        eq = np.concatenate([[-1], np.flatnonzero(np.diff(x)), [n - 1]]); st, ln = eq[:-1] + 1, np.diff(eq); lit = None
        for s, l in zip(st.tolist(), ln.tolist()):
            if l > 2:
                if lit is not None:
                    for q in range(lit, s, 128): e = min(s, q + 128); o.append(e - q - 1); o += r[q:e]
                    lit = None
                while l > 0:
                    m = min(128, l); o += bytes((257 - m, r[s])) if m > 1 else bytes((0, r[s])); l -= m
            elif lit is None: lit = s
        if lit is not None:
            for q in range(lit, n, 128): e = min(n, q + 128); o.append(e - q - 1); o += r[q:e]
        rows.append(bytes(o))
    return b"".join(struct.pack(">H", len(r)) for r in rows), b"".join(rows)


def write_psd(path, im, lay, flat, L, lum=1.):
    H, W = im.shape[:2]; P = struct.pack; solid = lambda c: [packbits(np.full((H, W), min(255, round(v * lum)), np.uint8)) for v in c]; rgb = lambda a: [packbits(a[..., i]) for i in range(3)]
    Ls = [("原图", rgb(im), None, 0), ("主体（去色、清晰度、远景压暗）", rgb(lay["body"]), None, 0), ("天空", rgb(lay["sky"]), lay["ms"], 0), ("远处的雾（在主体后面）", solid(BACK), lay["mb"], 0),
          ("雾光包边", solid(WRAP), lay["mw"], 0), ("前景飘雾（在主体前面）", solid(FRONT), lay["mf"], 0), ("整体色调", None, None, 1)]
    rec, data = [P(">H", len(Ls))], []
    for name, ch, mask, curve in Ls:
        cs = [] if curve else [(i, c) for i, c in enumerate(ch)] + ([(-2, packbits(mask))] if mask is not None else [])
        rec.append(P(">4I", 0, 0, 0, 0) if curve else P(">4I", 0, 0, H, W))
        if curve: rec.append(P(">H", 4) + b"".join(P(">hI", i, 2) for i in (-1, 0, 1, 2))); data += [b"\0\0"] * 4
        else:
            rec.append(P(">H", len(cs)) + b"".join(P(">hI", i, 2 + len(a) + len(b)) for i, (a, b) in cs))
            for _, (a, b) in cs: data += [b"\0\1", a, b]
        ex = (P(">I4I4B", 20, 0, 0, H, W, 0, 0, 0, 0) if mask is not None else P(">I", 0)) + P(">I", 0) + b"\5layer\0\0"
        u = P(">I", len(name)) + name.encode("utf-16-be"); u += b"\0" * (-len(u) % 4); ex += b"8BIMluni" + P(">I", len(u)) + u
        if curve:
            pt = [0, 32, 64, 96, 128, 160, 192, 214, 235, 255]; cv = lambda k: P(">H", len(pt)) + b"".join(P(">HH", int(L[v, k]), v) for v in pt)
            c = P(">BHI", 0, 1, 14) + b"".join(cv(k) for k in range(3)) + b"Crv " + P(">HI", 4, 3) + b"".join(P(">H", k + 1) + cv(k) for k in range(3)); c += b"\0" * (-len(c) % 4); ex += b"8BIMcurv" + P(">I", len(c)) + c
        rec.append(b"8BIMnorm" + bytes((255, 0, 24 if curve else 8, 0)) + P(">I", len(ex)) + ex)
    body = b"".join(rec) + b"".join(data); body += b"\0" * (len(body) % 2); m = rgb(flat)
    res = b"8BIM" + P(">HHI", 1005, 0, 16) + P(">IHHIHH", 300 << 16, 1, 1, 300 << 16, 1, 1)
    with open(path, "wb") as f:
        f.write(b"8BPS" + P(">H6xHIIHHI", 1, 3, H, W, 8, 3, 0) + P(">I", len(res)) + res + P(">II", 4 + len(body) + 4, len(body)) + body + P(">IH", 0, 1)); [f.write(a) for a, _ in m]; [f.write(b) for _, b in m]


def main():
    ap = argparse.ArgumentParser(); A = ap.add_argument
    A("photo"); A("--out"); A("--regions", help="手工分层 JSON"); A("--style", default="弥漫晨雾", choices=STYLES); A("--tone", default="warm", choices=TONES)
    A("--set", nargs="*", default=[], metavar="名称=数值", help="单独改参数，如 back=.4 spread=1"); A("--max", type=int, default=0, help="长边上限，0 为原尺寸"); A("--psd", action="store_true"); A("--preview-layers", action="store_true")
    a = ap.parse_args(); src = Path(a.photo); im = imread(src)
    if a.max and max(im.shape[:2]) > a.max: k = a.max / max(im.shape[:2]); im = cv2.resize(im, None, fx=k, fy=k, interpolation=cv2.INTER_AREA)
    k = min(1, 1400 / max(im.shape[:2])); s = cv2.resize(im, None, fx=k, fy=k, interpolation=cv2.INTER_AREA); 
    try: sky, dep = smart_layers(s)
    except (OSError, ValueError, cv2.error) as e: print("深度识别没跑起来，改用颜色粗分：", e); sky, dep = auto_layers(s)
    keep = np.zeros_like(sky)
    if a.regions: sky, dep, keep = apply_regions(s, sky, dep, a.regions)
    A0 = fit_photo(s, sky, dep); p = {**DEFAULT, **A0, **STYLES[a.style]}
    if STYLES[a.style]:                                 # 样式里的高度是相对值，换算到这张照片的远景范围
        t = lambda y: float(np.clip(A0["top"] + (y - DEFAULT["top"]) / (DEFAULT["base"] - DEFAULT["top"]) * (A0["base"] - A0["top"]), 0, 1)); p["top"] = t(p["top"]); p["base"] = max(t(p["base"]), p["top"] + .05)
    for kv in a.set:
        k, _, v = kv.partition("=")
        if k not in p: sys.exit(f"没有参数 {k}，可用：{', '.join(p)}")
        p[k] = float(v)
    out = Path(a.out) if a.out else src.with_name(src.stem + "_迷雾.jpg")
    if out.resolve() == src.resolve(): sys.exit("输出不能和原图同名。")
    if a.preview_layers: q = out.with_name(out.stem + "_分层.jpg"); imwrite(q, overlay(s, sky, dep, keep)); print("分层预览", q); return
    r, lay, flat, L = render(im, sky, dep, keep, p, a.tone, a.psd); imwrite(out, r, 95 if a.max else 100, source_meta(src)); print("按照片定的参数", {k: round(p[k], 2) for k in ("top", "base", "lx", "ly", "lum")}); print("成片", out, f"{r.shape[1]}x{r.shape[0]}")
    if a.psd: q = out.with_suffix(".psd"); write_psd(q, im, lay, flat, L, p["lum"]); print("分层", q, f"{q.stat().st_size >> 20} MB")


if __name__ == "__main__":
    main()
