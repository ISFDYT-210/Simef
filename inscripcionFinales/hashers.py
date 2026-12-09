"""
Hash liviano para las contraseñas provisorias de la carga masiva (#291).

El PBKDF2 de Django hace ≈1 millón de vueltas por contraseña: ~0,5 s cada una
en Vercel, así que 128 docentes no entran en el tiempo de una función. La
contraseña provisoria es aleatoria (generar_password_aleatoria), se usa una vez
y en el primer login Django la vuelve a guardar con el hash de siempre, porque
este no es el primero de PASSWORD_HASHERS.
"""
from django.contrib.auth.hashers import PBKDF2PasswordHasher


class PBKDF2ProvisoriaHasher(PBKDF2PasswordHasher):
    algorithm = 'pbkdf2_sha256_provisoria'
    iterations = 10_000


HASHER_PROVISORIO = PBKDF2ProvisoriaHasher.algorithm
