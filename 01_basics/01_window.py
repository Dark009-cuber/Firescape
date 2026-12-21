import pygame as pg

pg.display.init()
screen = pg.display.set_mode((960, 540))
screen.fill("white")
pg.display.flip()
pg.time.wait(1000)
pg.quit()
