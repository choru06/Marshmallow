# ZIP local header consistency
기준 `6e0fc25924f6a6250a04f371ccce7c80951d0bc1`. CPython 3.13.5의 ZipFile.open은 중앙 ZipInfo의 압축 방식/암호화 비트 및 중앙 patch/strong encryption bit를 사용한다. 로컬만 변경한 fixture는 일반 ZipFile.read에서 여전히 정상 payload를 반환한다. 기존 Marshmallow의 stored branch는 이를 그대로 통과시켰고 deflate branch의 로컬 method/암호화 검사는 payload 읽기 뒤에 분리되어 있었다. 두 방식의 공통 진입점에서 로컬 method가 중앙과 일치하는지, 로컬 암호화·patch·strong encryption bit가 없는지 검증한다. 기존 ZipFile filename/overlap 검사와 CRC, deflate exact span/end/size 확인을 유지한다. ZIP catalog inspection은 중앙 목록을 표시하는 기능이므로 변경하지 않는다. 신규 의존성/외부 코드 없음. stored member당 30-byte header read가 추가된다; 안전성 수정이며 속도 향상을 주장하지 않는다.
## 검증
실제 CPython zipfile/zlib에서 production _member_chunks 원본/후보 함수 조각을 로드. 원본 함수 FNV-1a 75b9e729, 후보 c11c637f (동일 함수 조각의 Git blob SHA-1 각각 4891cb021e7a0fab676ef363840bef412f2baa46, 641b0e02201ca7e18bc90e1b1ba5061ece2dea46). archive_fs의 CHUNK와 cancellation만 동일 정의로 제공. 테스트 원본 RED 11 subtest failures → 후보 GREEN 3/3, malformed 18조합과 정상 16조합 (directory/empty/UTF-8/extra/nonzero offsets/descriptor/large chunk). 실제 전체 repo checkout 불가로 public verify/extract integration test는 추가했으나 CI에서 실행해야 한다. 
```sh
python -m unittest discover -s apps/native/tests -p 'test_archive_local_header*.py' -v
```
