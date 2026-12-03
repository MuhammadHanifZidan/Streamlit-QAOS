from datetime import date
from pydantic import BaseModel

class OrderItemRow(BaseModel):          # bentuk data dari Express
    order_id: int
    order_code: str
    order_date: date
    status: str
    produk: str | None
    teknik: str | None
    material: str | None
    is_grosir_applied: bool
    quantity: int
    line_total: float

class KPI(BaseModel):                   # output ke React
    total_pesanan: int
    total_revenue: float
    total_quantity: int
    avg_order_value: float

class TimePoint(BaseModel):             # tren bulanan & revenue per tahun
    period: str
    value: float

class CategoryShare(BaseModel):         # pie chart
    label: str
    value: float

class TreemapNode(BaseModel):
    produk: str
    material: str
    value: float