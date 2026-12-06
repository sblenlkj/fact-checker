from fact_checker.application.errors import InvalidCredentials
from fact_checker.application.ports.password import PasswordPort
from fact_checker.application.ports.store import StorePort


class AuthService:
    def __init__(self, store: StorePort, passwords: PasswordPort):
        self.store = store
        self.passwords = passwords

    def register(self, username: str, password: str) -> dict:
        return self.store.create_user(username, self.passwords.hash(password))

    def authenticate(self, username: str, password: str) -> dict:
        user = self.store.get_user_by_name(username)
        if user is None or not self.passwords.verify(password, user["password_hash"]):
            raise InvalidCredentials("Incorrect username or password")
        return {"id": user["id"], "username": user["username"]}

    def get_user(self, user_id: str) -> dict:
        user = self.store.get_user(user_id)
        if user is None:
            raise InvalidCredentials("Invalid or expired access token")
        return user
