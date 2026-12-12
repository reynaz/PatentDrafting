"""
test_leak_filter.py — leak_filter.py için küçük testler. Çalıştırma (preprocess/ içinden): python tests/test_leak_filter.py
Her değişiklikten sonra çalıştırılır (regresyon).
"""
import copy
import json
import tempfile
from pathlib import Path

import subprocess
import sys

import sys as _sys
from pathlib import Path as _Path
_KOK = _Path(__file__).resolve().parents[1]  # preprocess/
for _alt in ("schemas", "steps"):
    if str(_KOK / _alt) not in _sys.path:
        _sys.path.insert(0, str(_KOK / _alt))

from leak_filter import birimlere_bol, filtrele, icerik_kelimeleri, patent_oku
from patent_schema import ModelCikti, PatentJson
from remove_references_code import turet

ISTEM1 = ("Buluş, kıvamlı ürünlerin kolay ve sağlıklı boşaltılmasını sağlayan ayarlanabilir pompalı "
          "servis kutusu olup özelliği; tutma yeri (1), girme deliği (2) ve pompa ucu (9) içermesidir.")
ISTEM2 = ("İstem 1'e göre kutu olup özelliği; pompa ucunun kenarlarının kutu gövdesinin iç kısmını "
          "aşağı doğru sıvayacak şekilde esnek malzemeden yapılmasıdır.")

TEMEL = {
    "surum": {"model_surumu": "test", "prompt_surumu": "-", "sema_surumu": "0.3"},
    "sayfa_turleri": ["ozet", "istemler", "tarifname"],
    "baslik": "**SERVİS KUTUSU**",
    "ozet_ham": {"metin": "Özet metni.", "sayfalar": [1]},
    "istemler": [
        {"no": 1, "metin": ISTEM1, "bagimsiz": True},
        {"no": 2, "metin": ISTEM2, "bagimsiz": False, "bagli_oldugu": [1], "bagimlilik_turu": "onceki_tum"},
    ],
    "tarifname": [
        {"bolum": "teknik_alan", "baslik": "**Teknik Alan**",
         "metin": "Buluş, mutfakta kullanılan servis kutuları ile ilgilidir."},
        {"bolum": "amac", "baslik": "**Buluşun Amacı**",
         "metin": ("Amaç, raflarda az yer kaplayan bir kutu sağlamaktır. " + ISTEM1.replace("Buluş,", "Buluş;")
                   + " Kutu, tutma yeri ve pompa ucu sayesinde kolay kullanılır ve sıcaklık (20 °C) korunur.")},
        {"bolum": "referans_listesi", "baslik": None, "metin": "1. Tutma yeri\n2. Girme deliği\n9. Pompa ucu"},
        {"bolum": "detayli_aciklama", "baslik": None,
         "metin": ("Tutma yerinden (1) bastırıldığında pompa ucu (9) ürünü iter. "
                   "Kutunun girme deliği (2) dar tutulmuştur ve ürün sızmaz.")},
        {"bolum": "diger", "baslik": "**Buluşun Sanayiye Uygulanma Biçimi**",
         "metin": "Pompa ucunun kenarlarının kutu gövdesinin iç kısmını aşağı doğru sıvayacak şekilde esnek malzemeden yapılmasıdır."},
    ],
    "referans_listesi": [{"no": "1", "ad": "Tutma yeri"}, {"no": "2", "ad": "Girme deliği"},
                         {"no": "9", "ad": "Pompa ucu"}],
}

hata = 0


def kontrol(ad, kosul):
    global hata
    print(f"  {'OK  ' if kosul else 'HATA'} {ad}")
    hata += not kosul


def patent_json_yap(model_ciktisi, pid="2099_000001"):
    """Pipeline'daki gibi: ModelCikti doğrulama -> remove_references (turet) -> PatentJson."""
    m = ModelCikti.model_validate(model_ciktisi)
    return PatentJson(id=pid, kaynak_pdf="test.pdf", bibliyografik=None, model=m, turetilmis=turet(m)).model_dump()


def calistir(model_ciktisi, surum="v0"):
    with tempfile.TemporaryDirectory() as d:
        yol = Path(d) / "2099_000001" / "patent.json"
        yol.parent.mkdir()
        yol.write_text(json.dumps(patent_json_yap(model_ciktisi), ensure_ascii=False), encoding="utf-8")
        return filtrele(patent_oku(yol), surum)


print("Cümle bölme")
for metin in ["A cümlesi. B cümlesi!\n\nC maddesi\nD maddesi", "Değer 3.5 mm. Sonraki $x=1.2$ cümle.", ""]:
    kontrol(f"birleştirince aynı metin: {metin[:25]!r}", "".join(b + a for b, a in birimlere_bol(metin)) == metin)

print("Temel davranış")
md, kayit, rapor = calistir(TEMEL)
kontrol("istem 1'i tekrar eden cümle silindi", "pompalı servis kutusu olup" not in md)
kontrol("istem tekrarı olmayan cümle kaldı", "raflarda az yer kaplayan" in md)
kontrol("referans etiketi yok", "(1)" not in md and "(9)" not in md)
kontrol("birim parantezi korundu", "(20 °C)" in md)
kontrol("referans listesi bloğu yok", "1. Tutma yeri" not in md)
kontrol("iç bölüm etiketi yazılmadı", "teknik_alan" not in md and "detayli_aciklama" not in md)
kontrol("özet ve istem metni yok", "Özet metni" not in md and "İstem 1'e göre" not in md)
kontrol("başlık ve blok başlıkları var", md.startswith("**SERVİS KUTUSU**") and "**Teknik Alan**" in md)
kontrol("kayıtta silinen cümle bağımsız kaynaklı", any(k["karar"] == "silindi" and k["kaynak"] == "bagimsiz" for k in kayit))
kontrol("boşalma koruması: diger bloğu boşalmadı", "esnek malzemeden" in md and rapor["bosalma_korumasi"] == 1)
kontrol("boşalan bölüm 0", rapor["bos_bolum"] == 0)
kontrol("unsur kaybı 0", rapor["unsur_kaybi"] == 0)

print("Unsur koruması")
t = copy.deepcopy(TEMEL)
t["tarifname"][3]["metin"] = "Tutma yerinden (1) bastırıldığında pompa ucu (9) ürünü iter."   # girme deliği artık yalnız istem tekrarı cümlesinde
md2, kayit2, rapor2 = calistir(t)
kontrol("tek geçtiği cümle korundu", "girme deliği" in md2)
kontrol("kayıtta unsur_korumasi", any(k["karar"] == "unsur_korumasi" for k in kayit2))
kontrol("unsur kaybı 0", rapor2["unsur_kaybi"] == 0)

print("Girdi yalnız patent.json")
with tempfile.TemporaryDirectory() as d:
    yol = Path(d) / "patent.json"
    yol.write_text(json.dumps(TEMEL, ensure_ascii=False), encoding="utf-8")
    try:
        patent_oku(yol)
        kontrol("ham model çıktısı reddedildi", False)
    except ValueError:
        kontrol("ham model çıktısı reddedildi", True)

print("Terim tanımı: yanlış alarm listesi (dar sürüm)")
kontrol("zayıf fiil terim sayılmaz", icerik_kelimeleri(["eden", "içermesidir", "yaparak", "üzere"]) == set())
kontrol("teknik fiil terim sayılır", icerik_kelimeleri(["kaplanmasıdır", "şifrelenerek"]) == {"kaplanmasıdır", "şifrelenerek"})

print("Terim koruması (v1)")
md0, _, r0 = calistir(TEMEL, "v0")
md1, kayit1, r1 = calistir(TEMEL, "v1")
kontrol("v0: yalnız istem tekrarında geçen terim kaybolur", "kıvamlı" not in md0 and r0["terim_kapsamasi"] < 1)
kontrol("v1: o terimi taşıyan cümle geri alındı", "kıvamlı" in md1 and r1["terim_korumasi"] >= 1)
kontrol("v1: kayıtta terim_korumasi", any(k["karar"] == "terim_korumasi" for k in kayit1))
kontrol("v1: terim kapsaması 1", r1["terim_kapsamasi"] == 1.0)
kontrol("v1: sürüm raporda", r1["filter_version"] == "filter_v1" and r0["filter_version"] == "filter_v0")
kontrol("v0 terim koruması yapmaz", r0["terim_korumasi"] == 0)
kontrol("istem tarafı ölçüsü raporda ve 0-1 arasında", 0 <= r1["bagimsiz_istemin_mdde_kalan_orani"] <= 1)
kontrol("v1'de geri gelen istem cümlesi istem tarafı ölçüsünü artırır",
        r1["bagimsiz_istemin_mdde_kalan_orani"] > r0["bagimsiz_istemin_mdde_kalan_orani"])
try:
    calistir(TEMEL, "v9")
    kontrol("bilinmeyen sürüm reddedildi", False)
except ValueError:
    kontrol("bilinmeyen sürüm reddedildi", True)

# Uçtan uca test (build_gold_patent_json.py -> leak_filter.py): test_pipeline_steps.py

print(f"\n{'HEPSİ GEÇTİ' if not hata else f'{hata} HATA'}")
raise SystemExit(1 if hata else 0)
