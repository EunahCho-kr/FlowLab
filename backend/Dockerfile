FROM python:3.12-slim
WORKDIR /app
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt
COPY . .
# 관리자 화면(/admin) CSS. whitenoise가 staticfiles/에서 준다
RUN python manage.py collectstatic --noinput
EXPOSE 8000
# 마이그레이션 후 서버 시작. 팀원·규칙 초깃값은 처음 한 번: docker compose exec backend python manage.py load_config
# --timeout 60: MR 메시지 작성이 LLM을 최대 30초 기다린다(넘으면 504 ai_timeout). 기본 30초면 그 전에 worker가 죽는다
# --threads 4: LLM을 기다리는 동안 다른 API가 막히지 않게
CMD ["sh", "-c", "python manage.py migrate --noinput && gunicorn config.wsgi:application --bind 0.0.0.0:8000 --workers 2 --threads 4 --timeout 60"]
