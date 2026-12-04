from app.schemas.base import EntityId, ORMResponse, Schema


class PromotionServiceCreate(Schema):
    promotion_id: EntityId
    service_id: EntityId


class PromotionServiceUpdate(Schema):
    promotion_id: EntityId = None
    service_id: EntityId = None


class PromotionServiceResponse(ORMResponse):
    id: EntityId
    promotion_id: EntityId
    service_id: EntityId
