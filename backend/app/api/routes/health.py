from fastapi import APIRouter

router = APIRouter()

@router.get("/health")
def health_check():
    return {
        "status": "healthy",
        "service": "MR PHOTOWALA & KINNU CLICKS API",
        "photographer": "MR PHOTOWALA & KINNU CLICKS"
    }
