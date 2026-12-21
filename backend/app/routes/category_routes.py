
from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy.orm import Session

from app.database import get_db
from app.models.grievance_category import GrievanceCategory

router = APIRouter(
    prefix="/api/categories",
    tags=["Categories"]
)


@router.get("/")
def get_categories(db: Session = Depends(get_db)):
    categories = db.query(GrievanceCategory).order_by(
        GrievanceCategory.category_code
    ).all()
    # This endpoint is public because the citizen submission form needs it.
    # Return only fields needed for selection and display; keep internal
    # assignment hints and policy notes out of the public response.
    return [
        {
            "category_code": item.category_code,
            "category": item.category,
            "subcategory": item.subcategory,
            "responsible_department_id": item.responsible_department_id,
            "responsible_department": item.responsible_department,
            "sla_days": item.sla_days,
            "sensitive": item.sensitive,
            "identity_hiding": item.identity_hiding,
            "default_priority": item.default_priority,
            "auto_resolution_allowed": item.auto_resolution_allowed,
        }
        for item in categories
    ]


@router.get("/{category_code}")
def get_category(
    category_code: str,
    db: Session = Depends(get_db)
):
    category = db.query(GrievanceCategory).filter(
        GrievanceCategory.category_code == category_code
    ).first()

    if not category:
        raise HTTPException(
            status_code=404,
            detail="Category not found"
        )

    return {
        "category_code": category.category_code,
        "category": category.category,
        "subcategory": category.subcategory,
        "department_id": category.responsible_department_id,
        "department_name": category.responsible_department,
        "default_assignee": category.default_assignee,
        "sla_days": category.sla_days,
        "sensitive": category.sensitive,
        "identity_hiding": category.identity_hiding,
        "default_priority": category.default_priority,
        "auto_resolution_allowed": category.auto_resolution_allowed,
        "policy_note": category.policy_note
    }
