import product_edition


if __name__ == '__main__':
    product_edition.current = product_edition.LITE
    from qq_ai_daddy import main
    raise SystemExit(main())
