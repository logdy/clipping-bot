"""Structurile de date comune tuturor modulelor."""
from dataclasses import asdict, dataclass, field
from typing import List, Optional


@dataclass
class Material:
    titlu: str
    url: Optional[str] = None


@dataclass
class Misiune:
    id: str
    titlu: str
    platforma: str
    sursa: str = ""
    retele: List[str] = field(default_factory=list)
    eur_la_1000: Optional[float] = None
    plata_min: Optional[float] = None
    plata_max: Optional[float] = None
    views_min: Optional[int] = None
    views_max: Optional[int] = None
    buget_consumat: Optional[float] = None
    buget_total: Optional[float] = None
    durata_min: Optional[int] = None
    durata_max: Optional[int] = None
    hashtaguri: List[str] = field(default_factory=list)
    cerinte: List[str] = field(default_factory=list)
    materiale: List[Material] = field(default_factory=list)
    avertismente: List[str] = field(default_factory=list)
    # setari pentru clipuri din orice sursa (platforma "liber")
    limba: str = "auto"                 # "auto", "ro", "en", ...
    tema: str = "auto"                  # "auto", "business", "gaming", "sport", "general"
    incadrare: str = "auto"             # "auto", "split2", "fata", "stream", "intreg"
    exclude: Optional[List[str]] = None  # None = toate filtrele (regulile campaniilor)
    cenzura: Optional[bool] = None       # None = da pentru "liber"
    canal: str = ""
    taguri: List[str] = field(default_factory=list)
    glosar: List[str] = field(default_factory=list)
    stil_subtitrari: Optional[dict] = None
    cerinta: str = ""                    # ce momente cauta AI-ul ("momentele despre bani")
    # numele persoanelor din campanie: titlul hook le poate folosi doar daca reies din text
    # sau dintr-o eticheta vizibila (nu se recunosc oameni dupa fata)
    persoane: List[str] = field(default_factory=list)

    @property
    def buget_ramas(self) -> Optional[float]:
        if self.buget_total is None or self.buget_consumat is None:
            return None
        return round(self.buget_total - self.buget_consumat, 2)

    def ca_dict(self) -> dict:
        return {**asdict(self), "buget_ramas": self.buget_ramas}
