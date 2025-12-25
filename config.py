import os
import logging

# Настройка логирования
logging.basicConfig(
    level=logging.INFO,
    format='%(asctime)s - %(name)s - %(levelname)s - %(message)s'
)
logger = logging.getLogger(__name__)


class Settings:
    """Класс для хранения конфигурации приложения"""

    # Redis конфигурация
    REDIS_HOST = os.getenv("REDIS_HOST", "10.20.14.85")
    REDIS_PORT = int(os.getenv("REDIS_PORT", 6379))
    REDIS_PASSWORD = os.getenv("REDIS_PASSWORD", "12cad3695a48bbdf5f71ffe60fdb6570")
    REDIS_DB = int(os.getenv("REDIS_DB", 0))
    REDIS_QUEUE_NAME = os.getenv("REDIS_QUEUE_NAME", "media_tasks")

    # MinIO конфигурация
    MINIO_ENDPOINT = os.getenv("MINIO_ENDPOINT", "http://10.20.14.37:9000")
    MINIO_ACCESS_KEY = os.getenv("MINIO_ACCESS_KEY", "ffde02481a547cf9")
    MINIO_SECRET_KEY = os.getenv("MINIO_SECRET_KEY", "4b317fb34f386c618468927694585b67")
    MINIO_BUCKET = os.getenv("MINIO_BUCKET", "media-processing")

    # Ограничения и настройки приложения
    ALLOWED_EXTENSIONS = {'mp4', 'avi', 'mov', 'mkv', 'webm'}
    MAX_FILE_SIZE = 100 * 1024 * 1024  # 100 MB
    API_HOST = "0.0.0.0"
    API_PORT = 8000

    @classmethod
    def validate(cls):
        """Проверка обязательных настроек"""
        required_settings = [
            'REDIS_HOST',
            'MINIO_ENDPOINT',
            'MINIO_ACCESS_KEY',
            'MINIO_SECRET_KEY',
            'MINIO_BUCKET'
        ]

        missing = []
        for setting in required_settings:
            if not getattr(cls, setting):
                missing.append(setting)

        if missing:
            logger.error(f"Отсутствуют обязательные настройки: {', '.join(missing)}")
            raise ValueError(f"Отсутствуют обязательные настройки: {', '.join(missing)}")

        logger.info("Все обязательные настройки присутствуют")


# Создаем экземпляр настроек
settings = Settings()

# Проверяем конфигурацию при импорте
try:
    settings.validate()
except ValueError as e:
    logger.error(f"Ошибка валидации конфигурации: {e}")
    raise
