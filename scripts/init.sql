\getenv app_password TWIGGY_PASSWORD
CREATE ROLE twiggy LOGIN PASSWORD :'app_password';
CREATE DATABASE twiggy OWNER twiggy;
