import pygame as pg

pg.display.init()
screen = pg.display.set_mode((960, 540))
image = pg.image.load("../assets/repin.png")
image = pg.transform.smoothscale(image, (512, 493))
rect = image.get_rect(center=(480, 270))

screen.fill("white")
screen.blit(image, rect)
pg.display.flip()
pg.time.wait(1000)
pg.quit()
