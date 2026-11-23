"""Set an administrative user's Argon2id password interactively."""

import argparse
from getpass import getpass

from argon2 import PasswordHasher
from sqlalchemy import MetaData, String, cast, func, select, update

from app.core.config import get_settings
from app.core.database import create_database_engine


def set_password(email: str, password: str, confirmation: str) -> bool:
    if password != confirmation:
        raise ValueError("Las contraseñas no coinciden.")
    if len(password) < 12:
        raise ValueError("La contraseña debe tener al menos 12 caracteres.")

    engine = create_database_engine(get_settings().database_url_writer)
    try:
        metadata = MetaData()
        metadata.reflect(bind=engine, only=["usuario"])
        user = metadata.tables["usuario"]
        if "password_hash" not in user.c:
            raise RuntimeError("Falta usuario.password_hash; aplica primero la migración aprobada.")
        predicate = func.lower(cast(user.c.correo, String)) == email.strip().lower()
        with engine.begin() as connection:
            matches = connection.execute(select(user.c.usuario_id).where(predicate).limit(2)).all()
            if len(matches) != 1:
                return False
            result = connection.execute(
                update(user).where(predicate).values(password_hash=PasswordHasher().hash(password))
            )
            return result.rowcount == 1
    finally:
        engine.dispose()


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--email", required=True, help="Correo exacto de la cuenta existente")
    args = parser.parse_args()
    password = getpass("Nueva contraseña (mínimo 12 caracteres): ")
    confirmation = getpass("Confirma la contraseña: ")
    try:
        updated = set_password(args.email, password, confirmation)
    except (ValueError, RuntimeError) as exc:
        parser.error(str(exc))
    if not updated:
        print("No se actualizó ninguna cuenta; verifica el correo.")
        return 1
    print("Contraseña actualizada con Argon2id.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
