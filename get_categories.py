"""
Утилита для просмотра всех категорий Kwork с их ID.
Запуск: python get_categories.py
"""
import asyncio
import os

from dotenv import load_dotenv
from kwork import Kwork

load_dotenv()


async def main() -> None:
    async with Kwork(
        login=os.environ["KWORK_LOGIN"],
        password=os.environ["KWORK_PASSWORD"],
        proxy=os.environ.get("PROXY_URL"),
    ) as api:
        categories = await api.get_categories()

    for parent in categories:
        print(f"\n[{parent.id}] {parent.name}")
        for sub in parent.subcategories or []:
            print(f"    [{sub.id}] {sub.name}")
            for child in sub.subcategories or []:
                print(f"        [{child.id}] {child.name}")


asyncio.run(main())
