import tornado.ioloop
import tornado.web
import tornado.gen
import asyncpg
import pandas as pd
from openpyxl import Workbook
import io
import os
import uuid
from tornado.concurrent import run_on_executor
from concurrent.futures import ThreadPoolExecutor

DB_CONFIG = {
    "user": "postgres",
    "password": "",
    "database": "mydb",
    "host": "127.0.0.1"
}

REPORTS_DIR = "reports"
os.makedirs(REPORTS_DIR, exist_ok=True)

class UploadHandler(tornado.web.RequestHandler):
    async def post(self):
        files = self.request.files.get("file", [])
        conn = await asyncpg.connect(**DB_CONFIG)

        job_id = str(uuid.uuid4())
        temp_files = []

        for f in files:
            temp_path = f"{REPORTS_DIR}/{job_id}_{f.filename}"
            with open(temp_path, "wb") as tmp:
                tmp.write(f.body)
            temp_files.append(temp_path)

            # Пример: парсим строки и сохраняем в БД
            content = f.body.decode("utf-8").splitlines()
            for line in content:
                parts = line.split(",")
                if len(parts) >= 2:
                    await conn.execute(
                        "INSERT INTO raw_data(col1, col2) VALUES($1, $2)",
                        parts[0], parts[1]
                    )

        await conn.close()

        # Запускаем фоновый анализ
        self.application.worker.submit_job(job_id, temp_files)

        self.write({"job_id": job_id, "status": "processing"})


class DownloadHandler(tornado.web.RequestHandler):
    async def get(self, job_id):
        report_path = f"{REPORTS_DIR}/{job_id}_report.xlsx"
        if os.path.exists(report_path):
            with open(report_path, "rb") as f:
                self.set_header("Content-Type",
                    "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet")
                self.set_header("Content-Disposition",
                    f"attachment; filename={job_id}_report.xlsx")
                self.write(f.read())
        else:
            self.set_status(404)
            self.write({"error": "Report not ready"})


class Worker:
    executor = ThreadPoolExecutor(max_workers=4)

    @run_on_executor
    def submit_job(self, job_id, files):
        # Анализ данных
        all_data = []
        for path in files:
            with open(path, "r", encoding="utf-8") as f:
                for line in f:
                    parts = line.strip().split(",")
                    if len(parts) >= 2:
                        all_data.append(parts)

        df = pd.DataFrame(all_data, columns=["col1", "col2"])
        stats = df.describe()

        # Формируем Excel
        wb = Workbook()
        ws = wb.active
        ws.title = "Statistics"
        for r in stats.itertuples():
            ws.append(r)

        report_path = f"{REPORTS_DIR}/{job_id}_report.xlsx"
        wb.save(report_path)


def make_app():
    app = tornado.web.Application([
        (r"/upload", UploadHandler),
        (r"/download/(.*)", DownloadHandler),
    ])
    app.worker = Worker()
    return app


if __name__ == "__main__":
    app = make_app()
    app.listen(8888)
    tornado.ioloop.IOLoop.current().start()
