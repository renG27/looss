from odoo import models, fields, api, _

class MrpTransferWizard(models.TransientModel):
    _name = 'mrp.transfer.wizard'
    _description = 'Wizard Create Transfer and PR from MO'

    production_id = fields.Many2one('mrp.production', string='MO Reference')
    summary_message = fields.Text(string='Ringkasan Assign', readonly=True)

    def _process_documents(self, create_spb=True, create_pr=True):
        moves_data = self.env.context.get('moves_to_transfer', []) if create_spb else []
        pr_data = self.env.context.get('pr_lines_data', []) if create_pr else []
        
        mo = self.production_id
        warehouse = mo.picking_type_id.warehouse_id
        main_loc = warehouse.lot_stock_id 
        pre_prod_loc = mo.location_src_id 

        log_messages = []

        if moves_data:
            move_lines = []
            for data in moves_data:
                move_lines.append((0, 0, {
                    'name': 'Auto Transfer for MO',
                    'product_id': data['product_id'],
                    'product_uom_qty': data['qty'],
                    'product_uom': data['uom_id'],
                    'location_id': main_loc.id,
                    'location_dest_id': pre_prod_loc.id,
                    'group_id': mo.procurement_group_id.id,
                    'origin': mo.name,
                }))

            picking_type = self.env['stock.picking.type'].search([('name', '=', 'SPB'), ('warehouse_id', '=', warehouse.id)], limit=1)
            if not picking_type:
                picking_type = self.env['stock.picking.type'].search([('code', '=', 'internal'), ('warehouse_id', '=', warehouse.id)], limit=1)

            if picking_type:
                picking = self.env['stock.picking'].create({
                    'picking_type_id': picking_type.id,
                    'location_id': main_loc.id,
                    'location_dest_id': pre_prod_loc.id,
                    'origin': mo.name,
                    'group_id': mo.procurement_group_id.id,
                    'move_ids_without_package': move_lines,
                })
                picking.action_confirm()
                log_messages.append(f"🚚 SPB <b>{picking.name}</b> berhasil dibuat untuk menarik barang dari WH-Stock.")
            else:
                log_messages.append("⚠️ SPB Gagal dibuat: Tipe Operasi 'SPB' tidak ditemukan!")

        if pr_data:
            pr_lines = []
            for pd in pr_data:
                pr_lines.append((0, 0, {
                    'product_id': pd['product_id'],
                    'name': pd['name'],
                    'product_qty': pd['qty'],
                    'product_uom_id': pd['uom_id'],
                }))
            
            existing_pr = self.env['purchase.request'].sudo().search([
                ('origin', '=', mo.name),
                ('state', 'in', ['draft', 'to_approve'])
            ], limit=1)
            
            job_id = mo.job_order_id.id if hasattr(mo, 'job_order_id') else False
            
            if existing_pr:
                existing_pr.sudo().write({'line_ids': pr_lines})
                log_messages.append(f"🛒 PR <b>{existing_pr.name}</b> berhasil di-update dengan tambahan komponen yang habis.")
            else:
                new_pr = self.env['purchase.request'].sudo().create({
                    'requested_by': self.env.user.id,
                    'origin': mo.name,
                    'description': f"Auto-generated PR for MO {mo.name} shortages",
                    'line_ids': pr_lines,
                    'job_order_id': job_id,
                })
                log_messages.append(f"🛒 PR <b>{new_pr.name}</b> berhasil diterbitkan untuk stok yang habis di wh-stock.")

        if log_messages:
            mo.message_post(body="<br/>".join(log_messages))
        elif not moves_data and not pr_data:
             mo.message_post(body="Tidak ada dokumen yang dibuat (Keranjang data kosong atau tidak ada kekurangan).")
        
        # Minta UI untuk reload layar form di belakangnya
        return {'type': 'ir.actions.client', 'tag': 'reload'}

    def action_create_spb_only(self):
        return self._process_documents(create_spb=True, create_pr=False)

    def action_create_spb_and_pr(self):
        return self._process_documents(create_spb=True, create_pr=True)
        
    def action_close_and_reload(self):
        return {'type': 'ir.actions.client', 'tag': 'reload'}