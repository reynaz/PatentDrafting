"""
pipeline_steps.py — preprocess pipeline'ının kod adımları. Model KULLANMAZ.

Kararlar: plan/sizinti-filtresi-kararlar.md (K17, K18, K21, K22, K28, K29).
Akış: plan/akis-semalari.md §4

  check_metadata()       model ÇALIŞMADAN önce: bu patent bizim veri setimize ait mi?
  generate_with_retry()  modeli çağırır; şemaya uymayan çıktıyı 1 kez yeniden dener, cache'e yazmaz (K29)
  validate_output()      model çalıştıktan sonra: model patenti düzgün okuyabildi mi?
  (remove_references()   remove_references_code.turet — temiz kopya)
  merge_metadata()       model çıktısı + temiz kopya + metadata -> patent.json (PatentJson)

Her kontrol bir Sonuc döndürür:
  durum = "gecti"   -> sıradaki adıma geç
          "elendi"  -> excluded.csv (kuralla elendi, işlem gerekmez)
          "hata"    -> errors.csv   (veri ya da model hatası, sebebi düzeltilip yeniden denenir)
"""
from __future__ import annotations

import json
from dataclasses import dataclass, field
from pathlib import Path
from typing import Callable, List, Optional, Tuple

from patent_schema import Bibliyografik, Metadata, ModelCikti, PatentJson, Turetilmis
from remove_references_code import OKUNAMADI

SMK_YURURLUK = "2017-01-10"         # bu tarihten önceki başvurular elenir (K28)
TARIFNAME_ALT_SINIR = 1500          # karakter; altındaysa bayrak (K28)
OTOMATIK_TEKRAR = 1                 # şemaya uymayan çıktı için (K29)


@dataclass
class Sonuc:
    durum: str                                   # "gecti" | "elendi" | "hata"
    asama: str                                   # "check_metadata" | "validate_output" | "merge_metadata"
    sebepler: List[str] = field(default_factory=list)
    bayraklar: List[str] = field(default_factory=list)
    bibliyografik: Optional[Bibliyografik] = None
    model: Optional[ModelCikti] = None

    def satir(self, pid: str) -> dict:
        """excluded.csv / errors.csv satırı: id, aşama, sebep (K18)."""
        return {"id": pid, "asama": self.asama, "sebep": "; ".join(self.sebepler)}


# ---------------------------------------------------------------------------
# 1. check_metadata — model çalışmadan önce
# ---------------------------------------------------------------------------
def check_metadata(pid: str, metadata: Optional[dict]) -> Sonuc:
    """metadata/<id>.json'u doğrular, hesaplanan alanları ekler (K21), K28 kurallarını uygular."""
    A = "check_metadata"
    if metadata is None:
        return Sonuc("hata", A, ["metadata dosyası yok"])
    try:
        m = Metadata.model_validate(metadata)
    except Exception as e:
        return Sonuc("hata", A, [f"metadata şemaya uymuyor: {' '.join(str(e).split())[:300]}"])

    # Veri hataları -> errors.csv
    hatalar = []
    if m.basvuru_no.replace("/", "_") != pid:                                   # K22
        hatalar.append(f"basvuru_no {m.basvuru_no} dosya adıyla ({pid}) eşleşmiyor")
    if m.basvuru_tarihi and m.basvuru_tarihi[:4] != m.basvuru_no[:4]:
        hatalar.append(f"başvuru tarihi yılı ({m.basvuru_tarihi[:4]}) başvuru numarasıyla ({m.basvuru_no[:4]}) uyuşmuyor")
    if m.basvuru_tarihi:
        sonra = [t for t in m.ruchan_tarihleri if t > m.basvuru_tarihi]
        if sonra:
            hatalar.append(f"rüçhan tarihi başvurudan sonra: {sonra}")
    if hatalar:
        return Sonuc("hata", A, hatalar)

    # Hesaplanan alanlar (K21)
    kesim = min(m.ruchan_tarihleri) if m.ruchan_tarihleri else m.basvuru_tarihi
    yabanci_ruchan = bool(m.ruchan_ulke) and m.ruchan_ulke.upper() != "TR"
    neden = []
    if yabanci_ruchan:
        neden.append(f"yabancı rüçhan ({m.ruchan_ulke})")
    if m.pct_basvuru_no:
        neden.append("PCT başvurusu")
    if m.epc_basvuru_no:
        neden.append("EPC başvurusu")
    if m.basvuru_dili and m.basvuru_dili.upper() != "TUR":
        neden.append(f"başvuru dili {m.basvuru_dili}")
    b = Bibliyografik(**m.model_dump(), kesim_tarihi=kesim, yabanci_ruchan=yabanci_ruchan,
                      yabanci_koken=bool(neden), yabanci_koken_neden=neden)

    # Eleme kuralları -> excluded.csv
    eleme = []
    if not m.basvuru_tarihi:
        eleme.append("başvuru tarihi yok")
    if neden:
        eleme.append("yabancı köken: " + ", ".join(neden))
    if m.basvuru_tarihi and m.basvuru_tarihi < SMK_YURURLUK:
        eleme.append(f"SMK öncesi başvuru ({m.basvuru_tarihi})")
    if eleme:
        return Sonuc("elendi", A, eleme, bibliyografik=b)
    return Sonuc("gecti", A, bibliyografik=b)


# ---------------------------------------------------------------------------
# 2. generate_with_retry — model çağrısı (K29)
# ---------------------------------------------------------------------------
def generate_with_retry(generate: Callable[[], str], cache: Path,
                        tekrar: int = OTOMATIK_TEKRAR) -> Tuple[Optional[dict], Optional[str]]:
    """generate(): modeli çağırıp ham JSON metnini döndüren fonksiyon (notebook'taki model çağrısı).

    - cache (model_output.json) varsa ve şemaya uyuyorsa model çağrılmaz.
    - Cache şemaya uymuyorsa silinir (eski bozuk cache patenti sonsuza kadar hatada tutmasın).
    - Şemaya uyan çıktı cache'e yazılır; uymayan YAZILMAZ. 1 + tekrar deneme yapılır.
    Döner: (çıktı, None) ya da (None, hata mesajı) -> hata mesajı errors.csv'ye gider.
    """
    if cache.exists():
        try:
            d = json.loads(cache.read_text(encoding="utf-8"))
            ModelCikti.model_validate(d)
            return d, None
        except Exception:
            cache.unlink()
    son_hata = None
    for deneme in range(1 + tekrar):
        try:
            d = json.loads(generate())
            ModelCikti.model_validate(d)
        except Exception as e:
            son_hata = f"deneme {deneme + 1}: {type(e).__name__}: {' '.join(str(e).split())[:300]}"
            continue
        cache.parent.mkdir(parents=True, exist_ok=True)
        cache.write_text(json.dumps(d, ensure_ascii=False, indent=2), encoding="utf-8")
        return d, None
    return None, f"model çıktısı {1 + tekrar} denemede de şemaya uymadı ({son_hata})"


# ---------------------------------------------------------------------------
# 3. validate_output — model çalıştıktan sonra
# ---------------------------------------------------------------------------
def validate_output(cikti: dict) -> Sonuc:
    """Model çıktısını şemaya göre doğrular, K28'in içerik kurallarını uygular."""
    A = "validate_output"
    try:
        m = ModelCikti.model_validate(cikti)
    except Exception as e:
        return Sonuc("hata", A, [f"şemaya uymuyor: {' '.join(str(e).split())[:300]}"])

    tarif = [b for b in m.tarifname if b.bolum != "referans_listesi"]
    tarif_uzunluk = sum(len(b.metin.strip()) for b in tarif)
    tum_metin = [m.ozet_ham.metin] + [b.metin for b in m.tarifname] + [i.metin for i in m.istemler]

    eleme = []
    if not m.istemler:
        eleme.append("hiç istem yok")
    if tarif_uzunluk == 0:
        eleme.append("tarifname tamamen boş")
    if any(OKUNAMADI in t for t in tum_metin):
        eleme.append("metinde [okunamadı] var")
    if eleme:
        return Sonuc("elendi", A, eleme, model=m)

    bayrak = []
    if tarif_uzunluk < TARIFNAME_ALT_SINIR:
        bayrak.append("tarifname_kisa")
    if not m.baslik:
        bayrak.append("baslik_yok")
    return Sonuc("gecti", A, bayraklar=bayrak, model=m)


# ---------------------------------------------------------------------------
# 4. merge_metadata — patent.json
# ---------------------------------------------------------------------------
def merge_metadata(pid: str, kaynak_pdf: str, model: ModelCikti, turetilmis: Turetilmis,
                   bibliyografik: Bibliyografik, ek_bayraklar: List[str] = ()) -> PatentJson:
    """Model çıktısı + temiz kopya + metadata -> patent.json. validate_output bayrakları eklenir."""
    if bibliyografik.basvuru_no.replace("/", "_") != pid:                       # K22
        raise ValueError(f"basvuru_no {bibliyografik.basvuru_no} ile id {pid} eşleşmiyor")
    bayraklar = list(dict.fromkeys(list(turetilmis.bayraklar) + list(ek_bayraklar)))
    tur = turetilmis.model_copy(update={"bayraklar": bayraklar})
    return PatentJson(id=pid, kaynak_pdf=kaynak_pdf, bibliyografik=bibliyografik,
                      model=model, turetilmis=Turetilmis.model_validate(tur.model_dump()))
