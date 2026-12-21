"""Три задания в одном файле. Запускаем из корня проекта."""
import pygame as pg

pg.display.init()
pg.font.init()
screen = pg.display.set_mode((960, 540))
font = pg.font.SysFont("arial,dejavusans,liberationsans", 23)
image = pg.image.load("assets/repin.png")
image = pg.transform.smoothscale(image, (512, 493))
rect = image.get_rect(center=(480, 270))

tasks = [
    "Посмотрите на картинку",
    "Определите возраст участников картины",
    "Определите взаимоотношения мужчины слева и женщины в черном",
]


def wait(limit_ms=None, allow_space=True):
    """Без лимита ждём пробел. С лимитом заканчиваем и по таймеру."""
    start = pg.time.get_ticks()
    while True:
        for event in pg.event.get():
            if event.type == pg.QUIT:
                raise SystemExit
            if event.type == pg.KEYDOWN:
                if event.key == pg.K_ESCAPE:
                    raise SystemExit
                if event.key == pg.K_SPACE and allow_space:
                    return "space"
        elapsed = pg.time.get_ticks() - start
        if limit_ms is not None and elapsed >= limit_ms:
            return "timer"
        pg.time.wait(1)


try:
    for task in tasks:
        # Инструкция остаётся на экране до нажатия пробела.
        screen.fill("white")
        label = font.render(task, True, "black")
        screen.blit(label, label.get_rect(center=(480, 270)))
        pg.display.flip()
        wait()

        screen.fill("white")
        pg.draw.line(screen, "black", (466, 270), (494, 270), 3)
        pg.draw.line(screen, "black", (480, 256), (480, 284), 3)
        pg.display.flip()
        wait(1000, allow_space=False)

        # У картины есть и второй способ завершить показ.
        screen.fill("white")
        screen.blit(image, rect)
        pg.display.flip()
        start = pg.time.get_ticks()
        reason = wait(3000)
        duration = pg.time.get_ticks() - start
        print(task, duration, "мс", reason)
finally:
    pg.quit()
