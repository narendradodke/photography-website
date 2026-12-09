import logging
from fastapi import APIRouter, HTTPException, Request, status
from app.models.booking import BookingCreate, BookingResponse
from app.services.storage_service import storage_service
from app.core.security import public_submission_rate_limiter

logger = logging.getLogger("lensframe.booking")
router = APIRouter()

@router.post("/booking", response_model=BookingResponse)
def create_booking(payload: BookingCreate, request: Request):
    client_ip = request.client.host if request.client else "unknown"
    if not public_submission_rate_limiter.is_allowed(f"booking:{client_ip}"):
        raise HTTPException(
            status_code=status.HTTP_429_TOO_MANY_REQUESTS,
            detail="Too many booking submissions. Please wait a moment before trying again."
        )

    try:
        booking_id = storage_service.create_booking(payload.model_dump())
        return BookingResponse(
            success=True,
            message="Booking enquiry received! MR PHOTOWALA & KINNU CLICKS will contact you within 24 hours to finalize details.",
            booking_id=booking_id
        )
    except Exception as e:
        logger.error("Failed to record booking: %s", type(e).__name__)
        raise HTTPException(status_code=500, detail="Failed to record booking. Please try again later.")
