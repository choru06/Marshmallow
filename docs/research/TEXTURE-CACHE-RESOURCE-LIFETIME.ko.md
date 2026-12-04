# 공개 기술 연구 27 — Qt 텍스처 캐시·디코딩 예산·리소스 수명

2026-12-04 · MAT-B03 / MAT-B05 / RES-01 / SR-05 · [재질 연구](MATERIAL-BLUR-ALPHA-BUDGET.ko.md)
환경: Linux 6.18.64, Python 3.13.5, Pillow 12.3.0. 실제 CPU PNG decode와 독립 LRU 비용 모형. QSG/GPU texture 생성이나 Qt 실행은 하지 않았다.

## 1. 기존 소스와 Qt 소유권

[main SurfaceShadow.qml @4c5c224](https://github.com/choru06/Marshmallow/blob/4c5c224cfbe725c6f09cb2514af867ab9d40baf3/companion-shell/SurfaceShadow.qml) (blob e27852f960a4f7946356e3db32c1e8fb3becdf70)에는 rasterSize, resizePending, paintMs, throttleAboveMs=4, paintedDepth의 양자화 및 geometry/strength/tone 변경 repaint가 이미 있다. #11의 shader loader 조건과 #12의 재질 캐시/Wayland capability를 통합하는 방향을 유지한다.

| 공식 API | 적용 경계 |
| --- | --- |
| [Qt Quick Default Renderer](https://doc.qt.io/qt-6/qtquick-visualcanvas-scenegraph-renderer.html) | batching/texture atlas가 renderer에서 관리됨. 여러 QML Image를 무조건 자체 atlas로 재구성하지 않음 |
| [QSGTexture](https://doc.qt.io/qt-6/qsgtexture.html) | render-thread 소유권, atlas subrect, sampling 제약; GPU 객체를 GUI thread에서 임의 해제하지 않음 |
| [QQuickWindow](https://doc.qt.io/qt-6/qquickwindow.html) | scene graph 초기화/무효화, createTextureFromImage와 releaseResources 계약. 대상 Qt 버전·backend별 수명 검증 |
| [QPixmapCache](https://doc.qt.io/qt-6/qpixmapcache.html) | GUI-side pixmap cache와 비용 제한; Qt Quick GPU texture 전체 메모리를 제한하는 API로 오해 금지 |
| [QML Image](https://doc.qt.io/qt-6/qml-qtquick-image.html) | sourceSize/cache/asynchronous의 의미; sourceSize가 모든 포맷에서 decode peak를 완전히 제한한다고 가정하지 않음 |

## 2. 실제 이미지 디코딩 실험

2048×2048 RGBA 단색 이미지의 PNG를 생성하고 BytesIO로 다시 읽어 load 및 tobytes를 호출했다.

| 항목 | 실측 bytes |
| --- | ---: |
| PNG 저장 스트림 | 21,243 |
| RGBA decoded bytes | 16,777,216 |

압축 파일 대비 decoded pixel bytes는 약 790배였다. 실제 process peak RSS/VRAM이 아니라 두 byte buffer의 길이이다. 단색 합성 입력은 압축이 매우 잘 되므로 일반 이미지의 비율로 일반화하지 않는다. 파일 크기만 검사해서는 디코딩 비용을 제어할 수 없다는 근거다. image dimension, pixel count, frame count, decoded bytes, 실제 decoder allocation/time을 각각 제한한다. 썸네일 생성 시 원본을 수정하지 않고 권한이 철회되면 cache 결과를 숨긴다.

## 3. 합성 LRU 모델

RGBA8 tight packing 가정, a=256×256, b/d=512×512, c=1024×512. 순서 a,b,a,c,a,b,d,a,b,c를 2MiB 및 4MiB cache에서 실행했다. GPU 할당이나 Qt 내부 캐시를 재현하지 않는다.

| budget | hit / 10 | eviction | peak bytes | 종료 keys |
| --- | ---: | ---: | ---: | --- |
| 2 MiB | 1 | 8 | 2,097,152 | c |
| 4 MiB | 5 | 2 | 3,407,872 | a,b,c |

```python
from PIL import Image
import io
from collections import OrderedDict
b=io.BytesIO();Image.new('RGBA',(2048,2048),(240,180,200,255)).save(b,format='PNG')
raw=b.getvalue();im=Image.open(io.BytesIO(raw));im.load()
print(len(raw),len(im.tobytes()))
sizes={'a':(256,256),'b':(512,512),'c':(1024,512),'d':(512,512)}
seq=['a','b','a','c','a','b','d','a','b','c']
for limit in (2*1024**2,4*1024**2):
    cache=OrderedDict();used=hits=evict=peak=0
    for key in seq:
        size=sizes[key][0]*sizes[key][1]*4
        if key in cache:
            hits+=1;cache.move_to_end(key);continue
        while used+size>limit and cache:
            _,old=cache.popitem(last=False);used-=old;evict+=1
        if size<=limit:
            cache[key]=size;used+=size;peak=max(peak,used)
    print(limit,hits,evict,peak,list(cache))
```

예산이 너무 작으면 반복적인 load/eviction이 늘 수 있다. 단순히 cache 용량을 크게 하는 것만으로 해결하지 않는다. 실제 사용 시 이미지/재질/썸네일의 시간 및 byte cost, 활성 surface의 참조와 pending GPU commands, 출력별 budget을 구분한다. pinned active asset은 안전한 시점에 release하고 새 요청의 비용이 초과되면 quality fallback 또는 요청 거부. 실제 render target/alignment/MSAA/mipmaps/compositor buffers/driver cache를 tight byte 산식에서 제외한다.

## 4. 적용 제안

- CPU decoded asset key: source identity/revision, requested size, decode options, color profile 및 version. GPU resource key는 추가로 renderer generation, output/DPR, format, sampling, texture usage. 소스 URL만으로 공유하지 않음.
- GUI model은 asset identity와 visibility를 소유, render thread는 texture generation/수명 소유. sceneGraphInvalidated 및 window/renderer 변경 시 오래된 GPU handle 폐기; CPU cache가 안전하고 권한이 유지될 때만 재사용.
- #11의 기존 per-surface pixel cap 및 shader fallback 유지. per-output aggregate budget, idle resource release, 재활성화 비용, async decode 취소 및 late reply rejection을 추가 검증. 다른 앱의 화면 texture를 캐싱하지 않는다.
- 이미지 decode worker가 UI를 block하지 않도록 bounded queue를 사용한다. 파일을 교체하거나 권한이 없어지면 기존 generation의 결과를 새 UI에 적용하지 않는다.

CACHE-01: 실제 QML/Qt renderer에서 visible/hidden/resize/DPR 변경·scene graph reset의 resource lifetime.
CACHE-02: decode dimensions/bytes/frame/time, 악성 파일 corpus, thumbnail 취소 및 scope invalidation.
CACHE-03: 동일 사용자 동작의 cache hit/miss/eviction, decoded bytes 및 process RSS/PSS, renderer memory 가능 시, actual frame p95/p99.
CACHE-04: 24시간 반복 open/close, 테마/출력 변경, render failure/software fallback, cache thrashing과 품질 단계의 A/B.
CACHE-05: Qt existing atlas/batching과 실제 custom cache의 중복 여부를 검증한 뒤 필요한 부분만 구현.

실제 CPU decode 및 독립 LRU 산술만 실행했다. 마시멜로의 GPU 메모리 누수를 확인했다거나 최적 cache budget을 확정한 것은 아니다.
