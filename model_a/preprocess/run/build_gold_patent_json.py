"""
build_gold_patent_json.py — gold set'i pipeline'daki sırayla patent.json'a çevirir.

Gold set dosyaları "modelin üretmesi beklenen çıktı"dır; bu yüzden model adımı yerine
gold JSON'u kullanılır. Geri kalan her adım gerçek pipeline'ın aynısıdır (akis-semalari.md §4):

  check_metadata()  ->  [model yerine gold JSON]  ->  validate_output()
                    ->  remove_references() (turet)  ->  merge_metadata()  ->  patent.json

Kullanım:
  python run/build_gold_patent_json.py <gold klasörü> <metadata klasörü> <çıktı klasörü>

Çıktılar:
  <çıktı>/<id>/patent.json   yalnız bütün kontrolleri geçen patentler (K17)
  <çıktı>/excluded.csv       kuralla elenenler (K18, K28)
  <çıktı>/errors.csv         veri / şema hataları (K18)
Sonra: python steps/leak_filter.py <çıktı klasörü> <filtre çıktı klasörü>
"""
import csv
import json
import re
import sys
from pathlib import Path

import sys as _sys
from pathlib import Path as _Path
_KOK = _Path(__file__).resolve().parents[1]  # preprocess/
for _alt in ("schemas", "steps"):
    if str(_KOK / _alt) not in _sys.path:
        _sys.path.insert(0, str(_KOK / _alt))

from pipeline_steps import check_metadata, merge_metadata, validate_output
from remove_references_code import turet

ID_DESENI = re.compile(r"\d{4}_\d{6}")


def csv_yaz(yol: Path, satirlar: list):
    with open(yol, "w", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, fieldnames=["id", "asama", "sebep"])
        w.writeheader()
        w.writerows(satirlar)


def main():
    if len(sys.argv) != 4:
        print(__doc__)
        sys.exit(1)
    gold, meta_klasor, cikti = (Path(a) for a in sys.argv[1:])
    cikti.mkdir(parents=True, exist_ok=True)
    elenen, hata, bayrakli, tamam = [], [], [], 0

    for yol in sorted(gold.rglob("*.json")):
        m = ID_DESENI.search(yol.stem)
        if not m:
            hata.append({"id": yol.stem, "asama": "dosya", "sebep": "dosya adında patent numarası yok"})
            continue
        pid = m.group(0)

        meta_yol = meta_klasor / f"{pid}.json"
        meta = json.loads(meta_yol.read_text(encoding="utf-8")) if meta_yol.exists() else None
        s1 = check_metadata(pid, meta)
        if s1.durum != "gecti":
            (elenen if s1.durum == "elendi" else hata).append(s1.satir(pid))
            continue

        try:
            cikti_json = json.loads(yol.read_text(encoding="utf-8"))
        except Exception as e:
            hata.append({"id": pid, "asama": "validate_output", "sebep": f"JSON okunamadı: {e}"})
            continue
        s2 = validate_output(cikti_json)
        if s2.durum != "gecti":
            (elenen if s2.durum == "elendi" else hata).append(s2.satir(pid))
            continue

        try:
            patent = merge_metadata(pid, str(yol.relative_to(gold)), s2.model, turet(s2.model),
                                    s1.bibliyografik, s2.bayraklar)
        except Exception as e:
            hata.append({"id": pid, "asama": "merge_metadata", "sebep": " ".join(str(e).split())[:300]})
            continue
        hedef = cikti / pid / "patent.json"
        hedef.parent.mkdir(parents=True, exist_ok=True)
        hedef.write_text(json.dumps(patent.model_dump(), ensure_ascii=False, indent=2), encoding="utf-8")
        tamam += 1
        if patent.turetilmis.bayraklar:
            bayrakli.append((pid, patent.turetilmis.bayraklar))

    csv_yaz(cikti / "excluded.csv", elenen)
    csv_yaz(cikti / "errors.csv", hata)
    print(f"patent.json yazılan: {tamam} · elenen: {len(elenen)} · hata: {len(hata)}")
    for s in elenen:
        print(f"  ELENDİ {s['id']} [{s['asama']}]: {s['sebep']}")
    for s in hata:
        print(f"  HATA   {s['id']} [{s['asama']}]: {s['sebep'][:200]}")
    for pid, b in bayrakli:
        print(f"  bayrak {pid}: {', '.join(b)}")


if __name__ == "__main__":
    main()
