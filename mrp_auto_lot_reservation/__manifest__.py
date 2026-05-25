{
    'name': 'MRP Auto Lot Reservation',
    'version': '16.0.1.0.0',
    'category': 'Manufacturing',
    'summary': 'Otomatis reservasi Lot/Serial Number pada Komponen MO',
    'author': 'DPS',
    'depends': ['mrp', 'stock','purchase_request'],
    'data': [
        'security/ir.model.access.csv', # Wajib ada hak akses buat model wizard
        'wizard/mrp_transfer_wizard_views.xml',
        'views/mrp_production_views.xml',
    ],
    'installable': True,
    'application': False,
    'license': 'LGPL-3',
}