from ecotana import create_app

app = create_app()

if __name__ == "__main__":
    ssl_context = "adhoc" if app.config["HTTPS"] and app.config["SECURE"] else None
    app.run(host="0.0.0.0", port=app.config["PORT"], debug=False, ssl_context=ssl_context)
