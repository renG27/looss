from odoo import models

class StockPicking(models.Model):
    _inherit = 'stock.picking'

    def button_validate(self):
        res = super(StockPicking, self).button_validate()

        for picking in self:
            if picking.origin and 'MO' in picking.origin:
                mo = self.env['mrp.production'].search([('name', '=', picking.origin)], limit=1)
                
                # Begitu barang pindah ke meja, otomatis pencet tombol Assign Available
                if mo and mo.state in ['confirmed', 'progress']:
                    mo.action_assign()
                    
        return res