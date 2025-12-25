import json
import uuid
import logging
from fastapi import FastAPI, File, UploadFile, HTTPException, Depends
from fastapi.middleware.cors import CORSMiddleware
from redis import Redis
import boto3
from botocore.exceptions import NoCredentialsError, ClientError
from config import settings

# Инициализация логгера
logger = logging.getLogger(__name__)

# Инициализация FastAPI
app = FastAPI(
    title="Unified Media Processing API Gateway",
    description="API Gateway для сервиса обработки медиафайлов",
    version="1.0.0"
)

# Настройка CORS
app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

# Инициализация зависимостей
redis_client = None
s3_client = None


def init_redis():
    """Инициализация подключения к Redis"""
    global redis_client
    try:
        redis_client = Redis(
            host=settings.REDIS_HOST,
            port=settings.REDIS_PORT,
            password=settings.REDIS_PASSWORD,
            db=settings.REDIS_DB,
            decode_responses=True
        )
        redis_client.ping()
        logger.info(f"Успешное подключение к Redis: {settings.REDIS_HOST}:{settings.REDIS_PORT}")
        return redis_client
    except Exception as e:
        logger.error(f"Ошибка подключения к Redis: {e}")
        raise


def init_minio():
    """Инициализация подключения к MinIO"""
    global s3_client
    try:
        s3_client = boto3.client(
            's3',
            endpoint_url=settings.MINIO_ENDPOINT,
            aws_access_key_id=settings.MINIO_ACCESS_KEY,
            aws_secret_access_key=settings.MINIO_SECRET_KEY,
            region_name='us-east-1'
        )

        # Проверка существования bucket и его создание при необходимости
        try:
            s3_client.head_bucket(Bucket=settings.MINIO_BUCKET)
            logger.info(f"Bucket '{settings.MINIO_BUCKET}' уже существует")
        except ClientError as e:
            error_code = e.response['Error']['Code']
            if error_code == '404':
                logger.info(f"Bucket '{settings.MINIO_BUCKET}' не существует. Создание...")
                s3_client.create_bucket(Bucket=settings.MINIO_BUCKET)
                logger.info(f"Bucket '{settings.MINIO_BUCKET}' успешно создан")
            else:
                logger.error(f"Ошибка при проверке bucket: {e}")
                raise
        return s3_client
    except Exception as e:
        logger.error(f"Ошибка инициализации MinIO: {e}")
        raise


# Зависимости для FastAPI
def get_redis():
    """Зависимость для получения Redis клиента"""
    if redis_client is None:
        init_redis()
    return redis_client


def get_s3():
    """Зависимость для получения S3 клиента"""
    if s3_client is None:
        init_minio()
    return s3_client


# События жизненного цикла приложения
@app.on_event("startup")
async def startup_event():
    """Инициализация при запуске приложения"""
    logger.info("Запуск API Gateway...")
    init_redis()
    init_minio()
    logger.info("API Gateway успешно запущен")


@app.on_event("shutdown")
async def shutdown_event():
    """Очистка ресурсов при остановке"""
    logger.info("Остановка API Gateway...")
    if redis_client:
        redis_client.close()
        logger.info("Подключение к Redis закрыто")
    logger.info("API Gateway остановлен")


# Вспомогательные функции
def allowed_file(filename: str) -> bool:
    """Проверка разрешенного формата файла"""
    return '.' in filename and \
        filename.rsplit('.', 1)[1].lower() in settings.ALLOWED_EXTENSIONS


# Эндпоинты API
@app.get("/")
async def root():
    """Корневой эндпоинт для проверки работоспособности"""
    return {
        "service": "Unified Media Processing API Gateway",
        "status": "active",
        "version": "1.0.0",
        "endpoints": {
            "submit_task": "/tasks/",
            "health_check": "/health/"
        }
    }


@app.get("/health/")
async def health_check(
        redis: Redis = Depends(get_redis),
        s3: boto3.client = Depends(get_s3)
):
    """Эндпоинт для проверки здоровья сервиса"""
    # Проверка Redis
    redis_status = "ok" if redis.ping() else "error"

    # Проверка MinIO
    try:
        s3.head_bucket(Bucket=settings.MINIO_BUCKET)
        minio_status = "ok"
    except:
        minio_status = "error"

    return {
        "status": "healthy" if redis_status == "ok" and minio_status == "ok" else "unhealthy",
        "timestamp": str(uuid.uuid1().time),
        "dependencies": {
            "redis": {
                "status": redis_status,
                "host": settings.REDIS_HOST,
                "port": settings.REDIS_PORT
            },
            "minio": {
                "status": minio_status,
                "endpoint": settings.MINIO_ENDPOINT,
                "bucket": settings.MINIO_BUCKET
            }
        }
    }


@app.post("/tasks/")
async def submit_task(
        file: UploadFile = File(...),
        redis: Redis = Depends(get_redis),
        s3: boto3.client = Depends(get_s3)
):
    """
    Эндпоинт для приема задач на обработку видео

    Принимает:
    - video file (multipart/form-data)

    Возвращает:
    - task_id для отслеживания статуса обработки
    - minio_path - путь к файлу в MinIO
    """
    try:
        # Проверка наличия файла
        if not file:
            raise HTTPException(status_code=400, detail="Файл не предоставлен")

        # Проверка формата файла
        if not allowed_file(file.filename):
            raise HTTPException(
                status_code=400,
                detail=f"Неподдерживаемый формат файла. Разрешены: {', '.join(settings.ALLOWED_EXTENSIONS)}"
            )

        # Проверка размера файла
        file_content = await file.read()
        file_size = len(file_content)

        if file_size > settings.MAX_FILE_SIZE:
            raise HTTPException(
                status_code=413,
                detail=f"Размер файла превышает максимально допустимый ({settings.MAX_FILE_SIZE // (1024 * 1024)} MB)"
            )

        # Возврат указателя файла в начало
        await file.seek(0)

        # Генерация уникального ID задачи
        task_id = str(uuid.uuid4())
        original_filename = file.filename
        file_extension = original_filename.rsplit('.', 1)[1].lower()
        minio_filename = f"{task_id}.{file_extension}"
        minio_path = f"tasks/{task_id}/{minio_filename}"

        # Загрузка файла в MinIO
        try:
            s3.put_object(
                Bucket=settings.MINIO_BUCKET,
                Key=minio_path,
                Body=file_content,
                ContentType=file.content_type
            )
            logger.info(f"Файл успешно загружен в MinIO: {minio_path}")
        except NoCredentialsError:
            logger.error("Ошибка аутентификации в MinIO")
            raise HTTPException(status_code=500, detail="Ошибка аутентификации в хранилище")
        except ClientError as e:
            logger.error(f"Ошибка загрузки файла в MinIO: {e}")
            raise HTTPException(status_code=500, detail=f"Ошибка загрузки файла в хранилище: {str(e)}")

        # Подготовка задачи для Redis
        task_data = {
            "task_id": task_id,
            "original_filename": original_filename,
            "minio_path": minio_path,
            "bucket": settings.MINIO_BUCKET,
            "file_format": file_extension,
            "status": "queued",
            "created_at": str(uuid.uuid1().time)
        }

        # Отправка задачи в очередь Redis
        try:
            redis.lpush(settings.REDIS_QUEUE_NAME, json.dumps(task_data))
            logger.info(f"Задача {task_id} успешно добавлена в очередь Redis")
        except Exception as e:
            logger.error(f"Ошибка добавления задачи в Redis: {e}")
            # Откат загрузки файла из MinIO при ошибке
            try:
                s3.delete_object(Bucket=settings.MINIO_BUCKET, Key=minio_path)
                logger.info(f"Файл откачен из MinIO после ошибки: {minio_path}")
            except Exception as rollback_error:
                logger.error(f"Ошибка отката файла из MinIO: {rollback_error}")

            raise HTTPException(status_code=500, detail=f"Ошибка добавления задачи в очередь: {str(e)}")

        # Возврат ответа клиенту
        return {
            "task_id": task_id,
            "status": "queued",
            "minio_path": minio_path,
            "original_filename": original_filename,
            "message": "Задача успешно принята в обработку"
        }

    except HTTPException:
        raise
    except Exception as e:
        logger.exception(f"Необработанное исключение: {e}")
        raise HTTPException(status_code=500, detail=f"Внутренняя ошибка сервера: {str(e)}")


if __name__ == "__main__":
    import uvicorn

    uvicorn.run(
        app,
        host=settings.API_HOST,
        port=settings.API_PORT,
        log_level="info"
    )