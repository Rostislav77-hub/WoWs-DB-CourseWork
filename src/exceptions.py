class CourseworkError(Exception):
    """Базова помилка бізнес-логіки проєкту."""


class NotFoundError(CourseworkError):
    """Сутність не знайдено в базі даних."""


class ValidationError(CourseworkError):
    """Помилка валідації вхідних даних."""


class ConflictError(CourseworkError):
    """Порушення унікальності або конфлікт бізнес-правил."""


class OptimisticLockError(CourseworkError):
    """Конфлікт версій при одночасному оновленні (optimistic locking)."""


class InsufficientResourcesError(CourseworkError):
    """Недостатньо ігрових ресурсів для операції."""


class ServerCapacityError(CourseworkError):
    """Перевищено максимальну місткість сервера."""