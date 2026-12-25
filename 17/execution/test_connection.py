from getpass import getpass

from muniquant_client import Client


SERVER_URL = "https://qualifier.muniquant.org"


def main():

    # Enter the bot key without displaying it
    bot_key = getpass("Enter your Bot Key: ").strip()

    if not bot_key:
        print("Bot Key is empty.")
        return

    try:
        with Client(SERVER_URL, bot_key) as client:

            # Read account information
            account = client.account()

            print("Connection successful!")
            print("Account authentication successful!")

            print("\nAvailable account fields:")
            print(list(account.keys()))

            # Read market information
            market = client.market()

            print("\nAvailable market fields:")
            print(list(market.keys()))

    except Exception as error:

        print("Connection failed.")
        print("Error type:", type(error).__name__)


if __name__ == "__main__":
    main()