"""Agentlərin giriş/çıxış sxemləri (Pydantic). LLM cavabları bu sxemlərə uyğun JSON qaytarır."""
from typing import Literal, Optional

from pydantic import BaseModel, Field


class Step(BaseModel):
    no: int = Field(description="Addımın sıra nömrəsi, 1-dən başlayır")
    action: str = Field(description="Nə edilir, qısa və əmr formasında")
    parameter: Optional[str] = Field(None, description="Dəqiq dəyər: təzyiq, temperatur, vaxt və s. Usta deməyibsə null")
    tool: Optional[str] = Field(None, description="Lazım olan alət və ya cihaz. Deyilməyibsə null")
    check: Optional[str] = Field(None, description="Addımın düzgün icra olunduğunu necə yoxlamaq. Deyilməyibsə null")
    if_wrong: Optional[str] = Field(None, description="Səhv olarsa nə etmək. Deyilməyibsə null")
    critical: bool = Field(description="Bu addım unudularsa və ya səhv edilərsə qəza və ya ciddi zərər ola bilərmi")
    safety: Optional[str] = Field(None, description="Bu addıma aid təhlükəsizlik xəbərdarlığı")


class Instruction(BaseModel):
    title: str
    equipment: str
    purpose: str = Field(description="Təlimatın məqsədi, bir cümlə")
    steps: list[Step]
    ppe: list[str] = Field(default_factory=list, description="Fərdi mühafizə vasitələri")
    warnings: list[str] = Field(default_factory=list, description="Ümumi xəbərdarlıqlar")


class GapQuestion(BaseModel):
    step_no: Optional[int] = Field(None, description="Aid olduğu addım, ümumi sualdırsa null")
    kind: Literal["missing_field", "vague", "missing_step", "order"]
    field: Literal["parameter", "check", "if_wrong", "new_step", "other"] = Field(
        description="Cavab təlimatın hansı sahəsinə yazılacaq")
    question: str = Field(description="Ustaya veriləcək konkret, qısa sual; addımın öz sözləri və gözlənilən cavab forması ilə")


class GapReport(BaseModel):
    completeness: int = Field(description="Təlimatın tamlıq faizi, 0-100")
    questions: list[GapQuestion]


class SafetyItem(BaseModel):
    step_no: Optional[int] = None
    warning: str
    ppe: list[str] = Field(default_factory=list)


class SafetyReport(BaseModel):
    items: list[SafetyItem]


class QAAnswer(BaseModel):
    answerable: bool = Field(description="Cavab təlimatda varsa true")
    answer: str
    source_steps: list[int] = Field(default_factory=list)


class QuizQuestion(BaseModel):
    step_no: Optional[int] = None
    question: str
    options: list[str] = Field(description="3 və ya 4 variant")
    correct_index: int
    explanation: str


class Quiz(BaseModel):
    questions: list[QuizQuestion]


class VisionCheck(BaseModel):
    status: Literal["match", "mismatch", "unclear"] = Field(
        description="match: foto ustanın sözlərini təsdiqləyir; mismatch: ziddiyyət var; unclear: fotoda görünmür")
    observation: str = Field(description="Fotoda konkret nə görünür (rəng, yer, yazı, lampa)")
    question: Optional[str] = Field(None, description="mismatch və ya unclear olduqda ustaya veriləcək konkret sual")


class SampleAnswer(BaseModel):
    answer: str = Field(description="Ustanın verə biləcəyi qısa, konkret cavab (1 cümlə)")


class SampleItem(BaseModel):
    no: int = Field(description="Sualın nömrəsi")
    answer: str


class SampleBatch(BaseModel):
    answers: list[SampleItem]


class Difference(BaseModel):
    aspect: Literal["value", "order", "missing_step", "safety", "check", "other"] = Field(
        description="value: rəqəm/dəyər fərqi; order: ardıcıllıq; missing_step: addım birində var, digərində yox; "
                    "safety: təhlükəsizlik/FMV fərqi; check: yoxlama üsulu fərqi")
    topic: str = Field(description="Fərqin qısa adı, məs. 'İş təzyiqi'")
    a: str = Field(description="A təlimatında necədir (yoxdursa 'Yoxdur')")
    b: str = Field(description="B təlimatında necədir (yoxdursa 'Yoxdur')")
    a_step: Optional[int] = Field(None, description="A-dakı addım nömrəsi, yoxdursa null")
    b_step: Optional[int] = Field(None, description="B-dəki addım nömrəsi, yoxdursa null")
    risk: Literal["high", "medium", "low"] = Field(description="Səhv variant seçilsə risk: insan/avadanlıq üçün")
    why: str = Field(description="Niyə vacibdir, bir cümlə")


class ConflictReport(BaseModel):
    summary: str = Field(description="Supervayzer üçün 1-2 cümləlik xülasə")
    differences: list[Difference]
    recommended: Literal["a", "b", "merge"] = Field(description="Hansı daha təhlükəsiz/tamdır və ya birləşdirmək lazımdır")
    recommendation: str = Field(description="Tövsiyə və səbəbi, 1-2 cümlə")
