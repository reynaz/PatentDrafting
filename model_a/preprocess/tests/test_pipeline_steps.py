"""
test_pipeline_steps.py — check_metadata, generate_with_retry, validate_output, merge_metadata testleri.
Çalıştırma (preprocess/ içinden): python tests/test_pipeline_steps.py   (her değişiklikten sonra)
"""
import copy
import json
import subprocess
import sys
import tempfile
from pathlib import Path

import sys as _sys
from pathlib import Path as _Path
_KOK = _Path(__file__).resolve().parents[1]  # preprocess/
for _alt in ("schemas", "steps"):
    if str(_KOK / _alt) not in _sys.path:
        _sys.path.insert(0, str(_KOK / _alt))

from pipeline_steps import check_metadata, generate_with_retry, merge_metadata, validate_output
from remove_references_code import turet

META = {
    "basvuru_no": "2025/015439", "alan": "A47", "basvuru_tarihi": "2025-10-17",
    "ruchan_tarihleri": [], "ruchan_ulke": None, "ipc": ["B65D 83/00"], "basvuru_dili": "TUR",
    "pct_basvuru_no": None, "epc_basvuru_no": None, "tescil_tarihi": "2026-03-23",
    "tescil_yayin_no": "TR 2025 015439 B", "arastirma_raporu_yayin_no": None, "kaynak": "detay_json",
}
PID = "2025_015439"
UZUN = "Kutu gövdesi içinde pompa bulunur ve ürün kolayca dışarı alınır. " * 40   # > 1500 karakter
CIKTI = {
    "surum": {"model_surumu": "gold", "prompt_surumu": "-", "sema_surumu": "0.3"},
    "sayfa_turleri": ["ozet", "istemler", "tarifname"],
    "baslik": "**SERVİS KUTUSU**",
    "ozet_ham": {"metin": "Özet.", "sayfalar": [1]},
    "istemler": [{"no": 1, "metin": "Bir kutu olup özelliği; pompa (1) içermesidir.", "bagimsiz": True}],
    "tarifname": [
        {"bolum": "teknik_alan", "baslik": "**Teknik Alan**", "metin": "Buluş servis kutuları ile ilgilidir."},
        {"bolum": "referans_listesi", "baslik": None, "metin": "1. Pompa"},
        {"bolum": "detayli_aciklama", "baslik": None, "metin": UZUN + " Pompa (1) ürünü iter."},
    ],
    "referans_listesi": [{"no": "1", "ad": "Pompa"}],
}

hata = 0


def kontrol(ad, kosul):
    global hata
    print(f"  {'OK  ' if kosul else 'HATA'} {ad}")
    hata += not kosul


def meta(**degisiklik):
    return {**META, **degisiklik}


def cikti(**degisiklik):
    d = copy.deepcopy(CIKTI)
    d.update(degisiklik)
    return d


print("check_metadata — geçen")
s = check_metadata(PID, META)
kontrol("yerli patent geçer", s.durum == "gecti")
kontrol("kesim tarihi = başvuru tarihi (rüçhan yok)", s.bibliyografik.kesim_tarihi == "2025-10-17")
kontrol("yabancı köken yok", s.bibliyografik.yabanci_koken is False and s.bibliyografik.yabanci_ruchan is False)
s = check_metadata(PID, meta(ruchan_tarihleri=["2025-03-01", "2025-01-15"], ruchan_ulke="TR"))
kontrol("yerli rüçhan geçer, kesim tarihi en erken rüçhan", s.durum == "gecti" and s.bibliyografik.kesim_tarihi == "2025-01-15")

print("check_metadata — excluded.csv")
for ad, m in [("başvuru tarihi yok", meta(basvuru_tarihi=None)),
              ("yabancı rüçhan", meta(ruchan_tarihleri=["2025-01-15"], ruchan_ulke="DE")),
              ("PCT başvurusu", meta(pct_basvuru_no="PCT/TR2025/050001")),
              ("EPC başvurusu", meta(epc_basvuru_no="EP25123456")),
              ("başvuru dili İngilizce", meta(basvuru_dili="ENG")),
              ("SMK öncesi", meta(basvuru_no="2016/015439", basvuru_tarihi="2016-12-30"))]:
    pid = m["basvuru_no"].replace("/", "_")
    s = check_metadata(pid, m)
    kontrol(f"{ad} -> elendi", s.durum == "elendi")
s = check_metadata("2017_000001", meta(basvuru_no="2017/000001", basvuru_tarihi="2017-01-10"))
kontrol("SMK yürürlük günü (10.01.2017) geçer", s.durum == "gecti")

print("check_metadata — errors.csv")
for ad, pid, m in [("metadata yok", PID, None),
                   ("şemaya uymayan metadata", PID, meta(basvuru_tarihi="17.10.2025")),
                   ("dosya adı eşleşmiyor (K22)", "2025_000001", META),
                   ("yıl uyuşmuyor", PID, meta(basvuru_tarihi="2024-10-17")),
                   ("rüçhan başvurudan sonra", PID, meta(ruchan_tarihleri=["2025-11-01"], ruchan_ulke="TR"))]:
    kontrol(f"{ad} -> hata", check_metadata(pid, m).durum == "hata")

print("validate_output")
s = validate_output(CIKTI)
kontrol("düzgün çıktı geçer, bayrak yok", s.durum == "gecti" and s.bayraklar == [])
kontrol("şemaya uymayan çıktı -> hata", validate_output(cikti(istemler="yok")).durum == "hata")
kontrol("hiç istem yok -> elendi", validate_output(cikti(istemler=[])).durum == "elendi")
bos = cikti(tarifname=[{"bolum": "detayli_aciklama", "baslik": "**Açıklama**", "metin": "  "},
                       {"bolum": "referans_listesi", "baslik": None, "metin": "1. Pompa"}])
kontrol("tarifname tamamen boş (referans listesi sayılmaz) -> elendi", validate_output(bos).durum == "elendi")
oku = cikti(); oku["tarifname"][0]["metin"] += " [okunamadı]"
kontrol("[okunamadı] -> elendi", validate_output(oku).durum == "elendi")
kisa = cikti(); kisa["tarifname"][2]["metin"] = "Kısa açıklama."
s = validate_output(kisa)
kontrol("tarifname < 1500 -> geçer + tarifname_kisa bayrağı", s.durum == "gecti" and "tarifname_kisa" in s.bayraklar)
s = validate_output(cikti(baslik=None))
kontrol("başlık yok -> geçer + baslik_yok bayrağı", s.durum == "gecti" and "baslik_yok" in s.bayraklar)

print("generate_with_retry (K29)")
with tempfile.TemporaryDirectory() as d:
    cache = Path(d) / "model_output.json"
    cevaplar = iter(["{bozuk", json.dumps(CIKTI)])
    sayac = {"n": 0}
    def gen():
        sayac["n"] += 1
        return next(cevaplar)
    out, h = generate_with_retry(gen, cache)
    kontrol("1. deneme bozuk, 2. deneme geçer", out is not None and h is None and sayac["n"] == 2)
    kontrol("geçen çıktı cache'e yazıldı", cache.exists())
    out, h = generate_with_retry(lambda: 1 / 0, cache)
    kontrol("cache varsa model çağrılmaz", out is not None)

    cache.unlink()
    sayac["n"] = 0
    def hep_bozuk():
        sayac["n"] += 1
        return json.dumps(cikti(istemler="yok"))
    out, h = generate_with_retry(hep_bozuk, cache)
    kontrol("iki deneme de bozuk -> hata, toplam 2 çağrı", out is None and h and sayac["n"] == 2)
    kontrol("bozuk çıktı cache'e yazılmadı", not cache.exists())

    cache.write_text(json.dumps(cikti(istemler="yok")), encoding="utf-8")
    out, h = generate_with_retry(lambda: json.dumps(CIKTI), cache)
    kontrol("eski bozuk cache silinip model yeniden çağrıldı", out is not None and json.loads(cache.read_text())["istemler"])

print("merge_metadata")
s1, s2 = check_metadata(PID, META), validate_output(kisa)
p = merge_metadata(PID, "x.json", s2.model, turet(s2.model), s1.bibliyografik, s2.bayraklar)
kontrol("patent.json oluştu, bibliyografik dolu", p.bibliyografik.kesim_tarihi == "2025-10-17")
kontrol("validate_output bayrağı patent.json'a eklendi", "tarifname_kisa" in p.turetilmis.bayraklar)
kontrol("ham metin etiketli kaldı (Model B hedefi)", "(1)" in p.model.istemler[0].metin)
kontrol("temiz kopyada etiket yok", "(1)" not in p.turetilmis.istemler[0].metin_temiz)
try:
    merge_metadata("2025_000001", "x.json", s2.model, turet(s2.model), s1.bibliyografik)
    kontrol("id eşleşmezse hata", False)
except ValueError:
    kontrol("id eşleşmezse hata", True)

print("Uçtan uca: build_gold_patent_json.py -> leak_filter.py")
with tempfile.TemporaryDirectory() as d:
    d = Path(d)
    (d / "gold" / "A47").mkdir(parents=True)
    (d / "metadata").mkdir()
    ornekler = {
        "2025_015439": (CIKTI, META),                                                    # geçer
        "2025_000002": (CIKTI, meta(basvuru_no="2025/000002", pct_basvuru_no="PCT/X")),  # yabancı köken
        "2025_000003": (cikti(istemler=[]), meta(basvuru_no="2025/000003")),              # istem yok
        "2025_000004": (cikti(istemler="yok"), meta(basvuru_no="2025/000004")),           # şema hatası
        "2025_000005": (CIKTI, None),                                                     # metadata yok
    }
    for pid, (c, m) in ornekler.items():
        (d / "gold" / "A47" / f"gold_{pid}.json").write_text(json.dumps(c, ensure_ascii=False), encoding="utf-8")
        if m:
            (d / "metadata" / f"{pid}.json").write_text(json.dumps(m, ensure_ascii=False), encoding="utf-8")
    r = subprocess.run([sys.executable, str(_KOK / "run" / "build_gold_patent_json.py"), str(d / "gold"), str(d / "metadata"),
                        str(d / "pj")], capture_output=True, text=True)
    kontrol("1 patent.json, 2 elenen, 2 hata", "yazılan: 1 · elenen: 2 · hata: 2" in r.stdout)
    exc = (d / "pj" / "excluded.csv").read_text(encoding="utf-8")
    err = (d / "pj" / "errors.csv").read_text(encoding="utf-8")
    kontrol("excluded.csv: yabancı köken ve istem yok", "2025_000002" in exc and "2025_000003" in exc)
    kontrol("errors.csv: şema hatası ve metadata yok", "2025_000004" in err and "2025_000005" in err)
    r = subprocess.run([sys.executable, str(_KOK / "steps" / "leak_filter.py"), str(d / "pj"), str(d / "out")], capture_output=True, text=True)
    kontrol("filtre yalnız geçen patenti işledi",
            "İşlenen patent: 1" in r.stdout and (d / "out" / "model_a_input" / "filter_v1" / f"{PID}.md").exists())

print(f"\n{'HEPSİ GEÇTİ' if not hata else f'{hata} HATA'}")
raise SystemExit(1 if hata else 0)
