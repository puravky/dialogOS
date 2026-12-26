from typing import Annotated

from fastapi import Depends, HTTPException, Request, status

from app.services import ChatService


def get_chat_service(request: Request) -> ChatService:
    service: ChatService | None = getattr(request.app.state, "chat_service", None)
    if service is None:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="Chat service is not configured",
        )
    return service


ChatServiceDependency = Annotated[ChatService, Depends(get_chat_service)]
